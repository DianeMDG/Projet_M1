"""Lecture du fichier Excel fourni, nettoyage et chargement des données nettoyées.

Deux usages :
  * `build_clean_data()` lit l'Excel une fois (lent : ~1 min), applique tous les
    traitements et écrit les fichiers de `data/clean/`. Appelé par le notebook
    00_nettoyage.
  * `load_market_data()` relit ces fichiers en une seconde. Appelé par tous les
    autres notebooks.

Chaque traitement est justifié en commentaire ; le notebook 00 en montre les effets.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import config
from .fx import convert_prices, convert_series

NA_STRINGS = ["#N/A", "#N/A N/A", "#N/A Invalid Security", "#N/A Field Not Applicable",
              "#N/A Requesting Data..."]
FX_COLUMNS = ["EURUSD", "EURGBP", "EURJPY", "EURCNY", "EURCAD"]
QUALI_COLUMNS = ["PX_TO_BOOK_RATIO", "PE_RATIO", "CUR_MKT_CAP", "COUNTRY", "EQY_DVD_YLD_IND",
                 "DVD_FREQ", "EQY_SH_OUT", "PX_LAST"]


# =========================================================================== lecture brute
def _to_numeric(df: pd.DataFrame) -> pd.DataFrame:
    """Remplace les codes d'erreur Bloomberg (#N/A...) par NaN et convertit en nombres."""
    return df.replace(NA_STRINGS, np.nan).apply(pd.to_numeric, errors="coerce")


def _read_price_sheet(sheets: dict, name: str) -> pd.DataFrame:
    """Onglets SPX_PX_LAST / SXXP_PX_LAST : colonne B = dates, ligne 1 = tickers.

    La colonne A ne contient que des métadonnées Bloomberg (dates de requête, devise,
    calendrier) : on l'ignore.
    """
    raw = sheets[name]
    prices = _to_numeric(raw.iloc[1:, 2:])
    prices.index = pd.to_datetime(raw.iloc[1:, 1]).rename("date")
    prices.columns = raw.iloc[0, 2:].astype(str).values
    return prices[~prices.index.isna()].sort_index()


def read_raw(xlsx_path: Path | str = config.RAW_XLSX) -> dict:
    """Lit tous les onglets utiles et les remet en forme, sans aucun traitement."""
    sheets = pd.read_excel(xlsx_path, sheet_name=None, header=None)

    # Indices de référence : chaque indice a sa propre colonne de dates (calendriers différents).
    ix = sheets["Index"]
    spx = pd.Series(pd.to_numeric(ix.iloc[1:, 1], errors="coerce").values,
                    index=pd.to_datetime(ix.iloc[1:, 0]), name="SPX").dropna()
    sxxp = pd.Series(pd.to_numeric(ix.iloc[1:, 3], errors="coerce").values,
                     index=pd.to_datetime(ix.iloc[1:, 2]), name="SXXP").dropna()

    # Change : colonne B = dates calendaires, ligne 1 = paires.
    fx_raw = sheets["Forex"]
    fx = _to_numeric(fx_raw.iloc[1:, 2:])
    fx.index = pd.to_datetime(fx_raw.iloc[1:, 1]).rename("date")
    fx.columns = fx_raw.iloc[0, 2:].astype(str).values

    # Composition et classification BICS : deux blocs côte à côte (SPX en A:F, SXXP en H:M).
    mem = sheets["Members"]
    blocks = []
    for start, region, ccy in [(0, "US", "USD"), (7, "Europe", "EUR")]:
        b = mem.iloc[1:, start:start + 6].dropna(how="all").copy()
        b.columns = ["ticker", "name", "bics1", "bics2", "bics3", "bics4"]
        b["region"], b["currency"] = region, ccy
        blocks.append(b)
    members = pd.concat(blocks).set_index("ticker")

    # Qualitatif aux trois dates.
    quali = {}
    for year in config.FUNDAMENTAL_DATES:
        q = sheets[f"Qualitativ_{year}"].iloc[1:, :9].copy()
        q.columns = ["ticker"] + QUALI_COLUMNS
        q = q.set_index("ticker").replace(NA_STRINGS, np.nan)
        for c in QUALI_COLUMNS:
            if c not in ("COUNTRY", "DVD_FREQ"):
                q[c] = pd.to_numeric(q[c], errors="coerce")
        quali[year] = q

    return {
        "spx_prices": _read_price_sheet(sheets, "SPX_PX_LAST"),
        "sxxp_prices": _read_price_sheet(sheets, "SXXP_PX_LAST"),
        "benchmarks": pd.concat([spx, sxxp], axis=1).sort_index(),
        "fx": fx.sort_index(),
        "members": members,
        "quali": quali,
    }


# =========================================================================== nettoyage
def build_calendar(raw: dict, min_share: float = 0.5) -> pd.DatetimeIndex:
    """Calendrier commun = jours où les marchés américain ET européen sont ouverts.

    Un marché est considéré ouvert un jour donné si au moins `min_share` de ses titres ont
    un prix ce jour-là. Cela écarte les jours fériés américains (environ 9 par an) et les
    jours où le Stoxx est fermé ou presque vide (24 et 31 décembre, certains lundis de
    Pentecôte) : il reste environ 246 jours par an.

    Pourquoi l'intersection plutôt que l'union :
      * sur l'union, un titre dont le marché est fermé aurait un rendement nul ce jour-là,
        ce qui ferait baisser artificiellement sa volatilité mesurée (davantage pour les
        titres américains) et fausserait les fenêtres « 1 an » ;
      * on ne perd aucune performance : les indices sont calculés à partir des niveaux de
        prix, et le mouvement d'un jour où un seul marché est ouvert est compté dans le
        rendement du jour commun suivant.
    """
    out = None
    for key in ("spx_prices", "sxxp_prices"):
        px = raw[key]
        days = px.index[px.notna().mean(axis=1) >= min_share]
        out = days if out is None else out.intersection(days)
    return out[out >= config.PRICE_START]


def clean_prices(raw: dict, calendar: pd.DatetimeIndex) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Aligne les prix sur le calendrier commun et reporte les prix manquants.

    Report limité à FFILL_LIMIT jours : au-delà, un trou est une vraie absence de cotation
    (suspension, titre pas encore coté) et doit rester NaN pour que le filtre d'éligibilité
    l'écarte. Les NaN avant la première cotation ne sont jamais remplis.
    Retourne les prix nettoyés et un tableau de diagnostic par titre.
    """
    prices = pd.concat([raw["spx_prices"], raw["sxxp_prices"]], axis=1)
    prices = prices.reindex(prices.index.union(calendar)).sort_index()
    prices = prices.ffill(limit=config.FFILL_LIMIT).reindex(calendar)
    # Un jour commun où un titre précis ne cote pas (suspension ponctuelle) garde le
    # dernier prix connu, dans la limite de FFILL_LIMIT jours.

    # Diagnostic : variations journalières extrêmes, souvent signes d'une donnée erronée.
    rets = prices.pct_change(fill_method=None)
    diag = pd.DataFrame({
        "first_date": prices.apply(lambda c: c.first_valid_index()),
        "last_date": prices.apply(lambda c: c.last_valid_index()),
        "pct_missing_after_first": prices.apply(
            lambda c: c.loc[c.first_valid_index():].isna().mean() if c.notna().any() else 1.0),
        "max_abs_daily_return": rets.abs().max(),
    })
    return prices, diag


def clean_fx(raw: dict, calendar: pd.DatetimeIndex) -> pd.DataFrame:
    """Taux de change sur le calendrier commun (le fichier couvre tous les jours calendaires)."""
    fx = raw["fx"][FX_COLUMNS]
    fx = fx.reindex(fx.index.union(calendar)).sort_index().ffill()
    return fx.reindex(calendar)


def clean_fundamentals(raw: dict, prices: pd.DataFrame, fx: pd.DataFrame,
                       members: pd.DataFrame) -> pd.DataFrame:
    """Met les données qualitatives en forme, en un tableau long (date, ticker).

    Traitements, tous justifiés dans le notebook 00 :
      * B/P = 1 / P/B et E/P = 1 / PER : ces rendements restent continus quand le
        dénominateur tend vers 0, et vont dans le même sens (« grand = bon marché »).
        Bloomberg renvoie #N/A pour un PER à bénéfice négatif : E/P reste NaN, et la
        composante est ignorée pour ce titre dans le score Value.
      * Rendement du dividende manquant = 0, avec le cas noté dans `dy_case` :
        « non_payer » si aucune fréquence de dividende (la société ne verse pas),
        « suspended » si une fréquence existe (dividende suspendu, surtout en 2020).
        Dans les deux cas le titre ne rapporte aucun dividende à cette date.
      * Capitalisation en millions d'EUR. Les capitalisations Bloomberg sont en devise
        locale (GBP, SEK, CHF, DKK, NOK, PLN...), en millions sauf en 2020 (unités).
        Le taux de conversion de chaque titre est déduit de son propre prix :
        prix de l'onglet de prix (EUR ou USD) / PX_LAST de l'onglet qualitatif (devise de
        cotation). Pour les titres cotés en pence, la capitalisation est en livres : on
        multiplie par 100.
    """
    out = []
    eurusd = fx["EURUSD"]
    eurgbp = fx["EURGBP"]
    for year, date in config.FUNDAMENTAL_DATES.items():
        q = raw["quali"][year].copy()
        d = prices.index[prices.index <= date][-1]
        px_sheet = prices.loc[:d].ffill().iloc[-1].reindex(q.index)

        # --- valorisation
        q["BP"] = np.where(q["PX_TO_BOOK_RATIO"] > 0, 1 / q["PX_TO_BOOK_RATIO"], np.nan)
        q["EP"] = 1 / q["PE_RATIO"]

        # --- dividendes
        dy_missing = q["EQY_DVD_YLD_IND"].isna()
        q["dy_case"] = np.select(
            [~dy_missing, dy_missing & q["DVD_FREQ"].isna()],
            ["payer", "non_payer"], default="suspended")
        q["DY"] = q["EQY_DVD_YLD_IND"].fillna(0.0) / 100.0   # en fraction

        # --- capitalisation en millions d'EUR
        mcap = q["CUR_MKT_CAP"].copy()
        mcap = np.where(mcap > 1e7, mcap / 1e6, mcap)       # 2020 : unités -> millions
        fx_quote = px_sheet / q["PX_LAST"]                    # devise de l'onglet de prix par unité de cotation
        sheet_ccy = members["currency"].reindex(q.index)
        to_eur = np.where(sheet_ccy == "USD", 1 / eurusd.loc[d], 1.0)
        fx_quote_eur = fx_quote * to_eur                      # EUR par unité de cotation
        # Coté en pence si 100 × (EUR par unité de cotation) ≈ EUR par livre = 1 / EURGBP.
        in_pence = ((fx_quote_eur * 100 * eurgbp.loc[d] - 1).abs() < 0.05) & sheet_ccy.eq("EUR")
        mcap_ccy_to_eur = np.where(in_pence, fx_quote_eur * 100, fx_quote_eur)
        q["mcap_eur_m"] = mcap * mcap_ccy_to_eur
        q["quoted_in_pence"] = in_pence

        q["date"] = date
        out.append(q.reset_index())

    f = pd.concat(out, ignore_index=True)
    keep = ["date", "ticker", "COUNTRY", "BP", "EP", "DY", "dy_case", "DVD_FREQ", "mcap_eur_m",
            "quoted_in_pence", "PX_TO_BOOK_RATIO", "PE_RATIO", "EQY_DVD_YLD_IND", "CUR_MKT_CAP",
            "EQY_SH_OUT", "PX_LAST"]
    return f[keep].rename(columns={"COUNTRY": "country", "DVD_FREQ": "dvd_freq"})


def build_clean_data(xlsx_path: Path | str = config.RAW_XLSX,
                     out_dir: Path | str = config.CLEAN_DIR) -> dict:
    """Pipeline complet : lit l'Excel, nettoie, écrit `data/clean/` et renvoie tout."""
    raw = read_raw(xlsx_path)
    calendar = build_calendar(raw)
    prices, diag = clean_prices(raw, calendar)
    fx = clean_fx(raw, calendar)
    members = raw["members"]
    fundamentals = clean_fundamentals(raw, prices, fx, members)
    benchmarks = raw["benchmarks"].reindex(raw["benchmarks"].index.union(calendar)).ffill(
        limit=config.FFILL_LIMIT).reindex(calendar)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    prices.to_parquet(out_dir / "prices.parquet")
    fx.to_parquet(out_dir / "fx.parquet")
    benchmarks.to_parquet(out_dir / "benchmarks.parquet")
    members.to_parquet(out_dir / "members.parquet")
    fundamentals.to_parquet(out_dir / "fundamentals.parquet")
    diag.to_parquet(out_dir / "price_diagnostics.parquet")
    return {"raw": raw, "prices": prices, "fx": fx, "benchmarks": benchmarks,
            "members": members, "fundamentals": fundamentals, "diagnostics": diag}


# =========================================================================== chargement
@dataclass
class MarketData:
    """Toutes les données nettoyées, avec les conversions de devise à la demande.

    prices       : dates × tickers, dans la devise de l'onglet d'origine (USD ou EUR)
    members      : ticker -> nom, BICS 1 à 4, région, devise
    fundamentals : tableau long (date, ticker) des données qualitatives nettoyées
    benchmarks   : SPX en USD, SXXP en EUR
    fx           : EURUSD, EURGBP, EURJPY, EURCNY, EURCAD
    """
    prices: pd.DataFrame
    fx: pd.DataFrame
    benchmarks: pd.DataFrame
    members: pd.DataFrame
    fundamentals: pd.DataFrame
    _cache: dict = field(default_factory=dict, repr=False)

    @property
    def price_currency(self) -> pd.Series:
        return self.members["currency"]

    def prices_in(self, currency: str = config.BASE_CURRENCY) -> pd.DataFrame:
        """Prix de tous les titres convertis dans `currency` (mis en cache)."""
        currency = currency.upper()
        if currency not in self._cache:
            self._cache[currency] = convert_prices(self.prices, self.price_currency, self.fx, currency)
        return self._cache[currency]

    def benchmark_in(self, name: str, currency: str = config.BASE_CURRENCY) -> pd.Series:
        """Indice de référence SPX ou SXXP converti dans `currency`."""
        native = {"SPX": "USD", "SXXP": "EUR"}[name]
        return convert_series(self.benchmarks[name].dropna(), native, self.fx, currency)

    def fundamentals_at(self, date: pd.Timestamp) -> pd.DataFrame:
        """Dernier jeu de données qualitatives publié à ou avant `date` (point-in-time).

        Avant le premier jeu (fin 2018), il n'existe aucune donnée qualitative : on renvoie
        un tableau vide, ce qui interdit par construction tout usage anticipé.
        """
        dates = sorted(d for d in self.fundamentals["date"].unique() if d <= date)
        if not dates:
            return self.fundamentals.iloc[0:0].set_index("ticker")
        return self.fundamentals[self.fundamentals["date"] == dates[-1]].set_index("ticker")

    def trading_day(self, date: pd.Timestamp) -> pd.Timestamp:
        """Dernier jour du calendrier à ou avant `date` (si `date` tombe un week-end)."""
        return self.prices.index[self.prices.index <= pd.Timestamp(date)][-1]


def load_market_data(clean_dir: Path | str = config.CLEAN_DIR) -> MarketData:
    """Relit les fichiers nettoyés (rapide)."""
    d = Path(clean_dir)
    return MarketData(
        prices=pd.read_parquet(d / "prices.parquet"),
        fx=pd.read_parquet(d / "fx.parquet"),
        benchmarks=pd.read_parquet(d / "benchmarks.parquet"),
        members=pd.read_parquet(d / "members.parquet"),
        fundamentals=pd.read_parquet(d / "fundamentals.parquet"),
    )
