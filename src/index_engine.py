"""Moteur de construction des indices.

Un indice est entièrement décrit par un `IndexSpec` (univers, style, sélection,
pondération). `ThematicIndex(spec).run(md, rebal_dates, end, currency)` applique la règle
à chaque date de rebalancement avec les seules données connues à cette date, puis suit
le panier jour par jour.

Entre deux rebalancements t_k et t_{k+1}, les poids sont fixés à la clôture de t_k et
chaque position évolue avec son prix (achat-conservation, sans frais) :

    I_t = I_{t_k} × Σ_i w_i(t_k) × P_i(t) / P_i(t_k)

Le même code sert à la calibration (rebalancements 2011-2017) et au test 2019-2021 :
seules les dates changent.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable

import pandas as pd

from . import config
from .data_loader import MarketData
from .fx import convert_series
from .universe import eligible_universe
from .weighting import compute_weights, market_cap_eur, select

ScoreFn = Callable[..., pd.Series]


@dataclass
class IndexSpec:
    """Règle complète d'un indice. Tous les champs ont une valeur par défaut raisonnable."""
    name: str
    # --- style
    factor: ScoreFn | None = None             # None = pas de style (indice géographique/sectoriel pur)
    factor_params: dict = field(default_factory=dict)
    # --- univers (dimension géographique et sectorielle)
    region: str = "global"                    # "global", "us", "europe"
    countries: list[str] | None = None
    exclude_countries: list[str] | None = None
    sectors: list[str] | None = None          # BICS niveau 1
    exclude_sectors: list[str] | None = None
    min_history: int = config.YEAR
    lookback: int = config.YEAR
    max_missing: float = 0.10
    extra_filters: list[Callable] = field(default_factory=list)   # f(md, date, univers) -> univers
    # --- sélection
    n: int | None = None
    pct: float | None = 0.20
    min_n: int = 15
    select_within: str | None = None          # "bics1" : sélection à l'intérieur de chaque secteur
    buffer: float | None = None
    # --- pondération
    weighting: str = "equal"                  # equal, cap, cap_score, score, inv_vol
    cap: float | None = config.MAX_WEIGHT
    vol_window: int = config.YEAR

    def with_(self, **changes) -> "IndexSpec":
        """Copie de la règle avec quelques paramètres modifiés (pratique pour les variantes)."""
        return replace(self, **changes)


@dataclass
class Rebalance:
    date: pd.Timestamp
    weights: pd.Series
    scores: pd.Series
    universe_size: int


@dataclass
class IndexResult:
    """Résultat d'un indice : niveau quotidien et historique des compositions."""
    name: str
    level: pd.Series
    rebalances: list[Rebalance]
    currency: str
    hedged: bool
    spec: IndexSpec | None = None
    _prices: pd.DataFrame | None = field(default=None, repr=False)

    @property
    def returns(self) -> pd.Series:
        return self.level.pct_change().dropna()

    def composition(self, i: int = -1) -> pd.Series:
        return self.rebalances[i].weights

    def turnover(self) -> pd.Series:
        """Rotation à chaque rebalancement : ½ Σ |w_nouveau - w_ancien dérivé|.

        Le premier rebalancement (construction) vaut 100 % par convention.
        """
        out, prev = {}, None
        for k, rb in enumerate(self.rebalances):
            if prev is None:
                out[rb.date] = 1.0
            else:
                drifted = self.drifted_weights(prev.date, rb.date, prev.weights)
                idx = drifted.index.union(rb.weights.index)
                out[rb.date] = 0.5 * (rb.weights.reindex(idx, fill_value=0)
                                      - drifted.reindex(idx, fill_value=0)).abs().sum()
            prev = rb
        return pd.Series(out, name="turnover")

    def drifted_weights(self, start: pd.Timestamp, at: pd.Timestamp, w: pd.Series) -> pd.Series:
        """Poids à `at` d'un panier fixé à `start` puis laissé dériver avec les prix."""
        px = self._prices[w.index].loc[start:at].ffill()
        v = w * px.iloc[-1] / px.iloc[0]
        return v / v.sum()

    def entries_exits(self) -> pd.DataFrame:
        """Titres entrants et sortants à chaque rebalancement."""
        rows, prev = [], set()
        for rb in self.rebalances:
            cur = set(rb.weights.index)
            for t in sorted(cur - prev):
                rows.append({"date": rb.date, "ticker": t, "mouvement": "entrée"})
            for t in sorted(prev - cur):
                rows.append({"date": rb.date, "ticker": t, "mouvement": "sortie"})
            prev = cur
        return pd.DataFrame(rows)

    def allocation(self, md: MarketData, by: str = "bics1") -> pd.DataFrame:
        """Répartition des poids à chaque rebalancement, par secteur (`bics1`), région ou pays."""
        from .universe import static_country
        labels = static_country(md) if by == "country" else md.members[by]
        return pd.DataFrame({rb.date: rb.weights.groupby(labels.reindex(rb.weights.index)).sum()
                             for rb in self.rebalances}).fillna(0.0)


class ThematicIndex:
    """Applique une `IndexSpec` aux dates de rebalancement et calcule le niveau de l'indice."""

    def __init__(self, spec: IndexSpec):
        self.spec = spec

    # ----------------------------------------------------------------------- une date
    def rebalance(self, md: MarketData, date: pd.Timestamp,
                  previous: pd.Index | None = None) -> Rebalance:
        s = self.spec
        date = md.trading_day(date)
        universe = eligible_universe(md, date, region=s.region, countries=s.countries,
                                     exclude_countries=s.exclude_countries, sectors=s.sectors,
                                     exclude_sectors=s.exclude_sectors, min_history=s.min_history,
                                     lookback=s.lookback, max_missing=s.max_missing)
        for f in s.extra_filters:
            universe = f(md, date, universe)

        if s.factor is None:
            scores = pd.Series(0.0, index=universe)
            selected = universe
        else:
            scores = s.factor(md, date, universe, **s.factor_params)
            groups = md.members[s.select_within] if s.select_within else None
            selected = select(scores, n=s.n, pct=s.pct, min_n=s.min_n, groups=groups,
                              previous=previous, buffer=s.buffer)
        if len(selected) == 0:
            raise ValueError(f"{s.name} : aucun titre sélectionné au {date.date()}")
        weights = compute_weights(md, date, selected, method=s.weighting, scores=scores,
                                  cap=s.cap, vol_window=s.vol_window)
        return Rebalance(date, weights.sort_values(ascending=False), scores, len(universe))

    # ----------------------------------------------------------------------- toute la période
    def run(self, md: MarketData, rebal_dates: list[pd.Timestamp] = config.REBAL_DATES,
            end: pd.Timestamp = config.TRACK_END, currency: str = config.BASE_CURRENCY,
            hedged: bool = False, base: float = 100.0) -> IndexResult:
        """Construit l'indice à chaque date de `rebal_dates` et le suit jusqu'à `end`.

        currency : devise d'expression de l'indice (EUR, USD, GBP, JPY, CNY, CAD).
        hedged   : si vrai, chaque titre contribue par son rendement dans sa devise d'origine
                   (couverture de change parfaite et gratuite) ; sinon le change est subi.
        """
        prices = md.prices if hedged else md.prices_in(currency)
        rebalances, prev = [], None
        for d in rebal_dates:
            rb = self.rebalance(md, d, previous=prev)
            rebalances.append(rb)
            prev = rb.weights.index
        level = chain_portfolio(prices, [(rb.date, rb.weights) for rb in rebalances],
                                md.trading_day(end), base)
        return IndexResult(self.spec.name, level, rebalances, currency, hedged, self.spec, prices)


# =========================================================================== outils communs
def chain_portfolio(prices: pd.DataFrame, schedule: list[tuple[pd.Timestamp, pd.Series]],
                    end: pd.Timestamp, base: float = 100.0) -> pd.Series:
    """Niveau d'un portefeuille rebalancé aux dates de `schedule`, en achat-conservation.

    Un titre qui cesse de coter pendant une période garde son dernier prix (sa valeur est
    figée jusqu'au rebalancement suivant) : hypothèse prudente, sans information future.
    """
    pieces, level = [], base
    for k, (d, w) in enumerate(schedule):
        stop = schedule[k + 1][0] if k + 1 < len(schedule) else end
        px = prices[w.index].loc[d:stop].ffill()
        rel = px / px.iloc[0]
        path = level * rel.mul(w, axis=1).sum(axis=1)
        pieces.append(path if k == 0 else path.iloc[1:])
        level = path.iloc[-1]
    return pd.concat(pieces).rename("level")


def parent_benchmark(md: MarketData, region: str, rebal_dates: list[pd.Timestamp],
                     end: pd.Timestamp = config.TRACK_END, currency: str = config.BASE_CURRENCY,
                     base: float = 100.0) -> pd.Series:
    """Indice parent pondéré par la capitalisation, dans `currency`, base 100 au premier rebalancement.

    us -> S&P 500 ; europe -> Stoxx 600 ; global -> composite des deux, pondéré par leurs
    capitalisations totales à chaque rebalancement puis laissé dériver (comme un indice
    mondial capitalisé de type MSCI World restreint à ces deux zones).
    """
    region = region.lower()
    start = md.trading_day(rebal_dates[0])
    stop = md.trading_day(end)
    legs = pd.DataFrame({"SPX": md.benchmark_in("SPX", currency),
                         "SXXP": md.benchmark_in("SXXP", currency)}).ffill()
    if region in ("us", "europe"):
        s = legs["SPX" if region == "us" else "SXXP"].loc[start:stop]
        return (base * s / s.iloc[0]).rename("parent")
    schedule = []
    for d in rebal_dates:
        d = md.trading_day(d)
        m = md.members
        w = {}
        for reg, leg in [("US", "SPX"), ("Europe", "SXXP")]:
            mc, _ = market_cap_eur(md, d, m.index[m["region"] == reg])
            w[leg] = mc.sum()
        w = pd.Series(w)
        schedule.append((d, w / w.sum()))
    return chain_portfolio(legs, schedule, stop, base).rename("parent")


def equal_weight_benchmark(md: MarketData, spec: IndexSpec, rebal_dates: list[pd.Timestamp],
                           end: pd.Timestamp = config.TRACK_END,
                           currency: str = config.BASE_CURRENCY) -> IndexResult:
    """Univers de départ de l'indice, équipondéré, mêmes filtres et mêmes dates.

    Ce benchmark isole l'effet du style de l'effet de pondération : un indice de style
    équipondéré qui bat le S&P 500 peut ne le devoir qu'à l'équipondération.
    """
    ew = spec.with_(name=f"Univers équipondéré ({spec.region})", factor=None, weighting="equal",
                    cap=None, select_within=None, extra_filters=[])
    return ThematicIndex(ew).run(md, rebal_dates, end, currency)
