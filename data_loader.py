"""
data_loader.py
==============
Module de chargement, nettoyage, alignement et audit de la base de données
``Data_projets_M1EEF - fige.xlsx`` (Projet Python M1 Économie-Finance,
Université Paris Dauphine).

Principes directeurs (justifiés pour le rendu et la soutenance)
----------------------------------------------------------------
1. **Zéro modification destructive silencieuse** : chaque correction ou
   suppression (ex. 3 séances américaines intégralement à ``NaN``, chaînes
   ``#N/A Field Not Applicable``) est journalisée dans ``audit``.
2. **Respect des calendriers natifs** : ``prices_spx`` conserve le calendrier US
   (en USD) et ``prices_sxxp`` le calendrier FR (en EUR). Des vues alignées
   (union ou intersection stricte) sont fournies séparément.
3. **Gestion asymétrique des valeurs manquantes** :
   - Pré-IPO / scissions : les ``NaN`` avant la première cotation valide sont
     **strictement conservés** (aucun ``bfill`` pour éviter d'inventer des
     rendements nuls artificiels).
   - Trous internes ponctuels : ``ffill(limit=5)`` appliqué **uniquement entre
     la première et la dernière cotation valide** de chaque titre (évite de
     propager des prix figés après une radiation comme ``TWTR UN`` le 28/10/2022).
4. **Absence de winsorisation à la source** : ``PE_RATIO`` et
   ``PX_TO_BOOK_RATIO`` restent bruts ici ; la winsorisation (ex. 1%/99% ou
   ±3σ) doit être appliquée au moment du calcul de Z-score dans le module de
   facteur *Value* afin de préserver l'intégrité des données brutes.
5. **Reconstruction de la capitalisation boursière** : ``CUR_MKT_CAP`` brute
   n'est pas exploitable directement (rupture d'échelle ×10⁶ en 2020 sauf
   ``1COV GY``, écarts de cohérence internes, devises locales hétérogènes
   incluant les pence GBX, et devises absentes de ``Forex`` comme CHF/SEK/NOK/
   DKK/PLN). On reconstruit ``MKT_CAP_RECON_M_*`` à partir de
   ``EQY_SH_OUT × PX_LAST`` issu des onglets de prix (déjà en EUR ou USD) et
   converti via ``EURUSD`` à la date exacte de snapshot.

Utilisation rapide
------------------
>>> from data_loader import load_clean_data, get_eligible_tickers, get_aligned_prices
>>> data = load_clean_data("Data_projets_M1EEF - fige.xlsx")
>>> px_eur = get_aligned_prices(data, currency="EUR", calendar_mode="union")
>>> elig_2018 = get_eligible_tickers(px_eur, "2017-12-28", "2018-12-28", min_coverage=0.90)
"""

from __future__ import annotations

import os
import pickle
import time
from typing import Any, Dict, List, Literal, Optional, Tuple, Union

import numpy as np
import pandas as pd
import openpyxl


# =============================================================================
# CONSTANTES ET RÉFÉRENTIELS
# =============================================================================

# Mapping complet des 25 codes pays Bloomberg présents dans Qualitativ_2018..2020
# (Attention : en nomenclature Bloomberg, DE = Danemark et GE = Allemagne !)
COUNTRY_MAP_FR: Dict[str, str] = {
    "AS": "Autriche",
    "BD": "Bermudes",
    "BE": "Belgique",
    "CL": "Chili",
    "DE": "Danemark",
    "F+": "Îles Féroé",
    "FI": "Finlande",
    "FR": "France",
    "GB": "Royaume-Uni",
    "GE": "Allemagne",
    "IR": "Irlande",
    "IS": "Israël",
    "IT": "Italie",
    "JO": "Jordanie",
    "LX": "Luxembourg",
    "MB": "Malte",
    "NE": "Pays-Bas",
    "NO": "Norvège",
    "PD": "Pologne",
    "PO": "Portugal",
    "SA": "Afrique du Sud",
    "SP": "Espagne",
    "SW": "Suède",
    "SZ": "Suisse",
    "US": "États-Unis",
}

COUNTRY_MAP_EN: Dict[str, str] = {
    "AS": "Austria",
    "BD": "Bermuda",
    "BE": "Belgium",
    "CL": "Chile",
    "DE": "Denmark",
    "F+": "Faroe Islands",
    "FI": "Finland",
    "FR": "France",
    "GB": "United Kingdom",
    "GE": "Germany",
    "IR": "Ireland",
    "IS": "Israel",
    "IT": "Italy",
    "JO": "Jordan",
    "LX": "Luxembourg",
    "MB": "Malta",
    "NE": "Netherlands",
    "NO": "Norway",
    "PD": "Poland",
    "PO": "Portugal",
    "SA": "South Africa",
    "SP": "Spain",
    "SW": "Sweden",
    "SZ": "Switzerland",
    "US": "United States",
}

# Colonnes numériques présentes dans les onglets Qualitativ_2018..2020
QUAL_NUMERIC_COLS: Tuple[str, ...] = (
    "PX_TO_BOOK_RATIO",
    "PE_RATIO",
    "CUR_MKT_CAP",
    "EQY_DVD_YLD_IND",
    "EQY_SH_OUT",
    "PX_LAST",
)

# Devises couvertes par l'onglet Forex (15 paires croisées)
SUPPORTED_CURRENCIES: Tuple[str, ...] = ("EUR", "USD", "GBP", "JPY", "CNY", "CAD")

# Version du schéma de cache (incrémenter si la structure retournée change)
_CACHE_SCHEMA_VERSION = "1.0"


# =============================================================================
# LECTURE RAPIDE DES ONGLETS EXCEL
# =============================================================================

def _read_sheet_fast(wb: openpyxl.Workbook, sheet_name: str) -> List[Tuple[Any, ...]]:
    """Lit un onglet via openpyxl en mode read_only (nettement plus rapide que
    pd.read_excel sur les grandes matrices de prix)."""
    ws = wb[sheet_name]
    return list(ws.iter_rows(values_only=True))


def _apply_internal_ffill(
    prices: pd.DataFrame,
    limit: int = 5,
) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """
    Applique un forward-fill limité **uniquement sur les trous internes**
    (strictement compris entre la première et la dernière cotation valide
    de chaque titre).

    Pourquoi ?
    - Avant la première cotation (pré-IPO / scission) : conserver les NaN évite
      d'inventer des rendements nuls artificiels.
    - Après la dernière cotation (radiation / OPA, ex. TWTR UN le 28/10/2022) :
      ne pas prolonger artificiellement un prix figé.
    - Entre les deux : comble les jours fériés isolés, fermetures partielles
      ou micro-suspensions (limit=5 jours ouvrés maximum).
    """
    mask_after_first = prices.notna().cummax()
    mask_before_last = prices.iloc[::-1].notna().cummax().iloc[::-1]
    internal_mask = mask_after_first & mask_before_last

    internal_na_before = int((internal_mask & prices.isna()).sum().sum())
    filled = prices.ffill(limit=limit).where(internal_mask, prices)
    internal_na_after = int((internal_mask & filled.isna()).sum().sum())
    leading_na = int((~mask_after_first).sum().sum())
    trailing_na = int((mask_after_first & ~mask_before_last).sum().sum())

    stats = {
        "leading_na_preserved": leading_na,
        "trailing_na_preserved": trailing_na,
        "internal_na_before_ffill": internal_na_before,
        "internal_na_after_ffill": internal_na_after,
        "internal_na_filled": internal_na_before - internal_na_after,
    }
    return filled, stats


def _detect_extreme_returns(
    prices: pd.DataFrame,
    universe_label: str,
    start_date: str = "2010-04-01",
    end_date: str = "2021-12-31",
    threshold: float = 0.50,
) -> pd.DataFrame:
    """
    Repère (sans jamais les modifier ni les supprimer) les variations
    journalières extrêmes ``|r| > threshold`` afin de les auditer et les
    commenter dans le notebook.
    """
    sub = prices.loc[start_date:end_date]
    prev_px = sub.shift(1)
    rets = sub.pct_change(fill_method=None)

    mask = rets.abs() > threshold
    if not mask.any().any():
        return pd.DataFrame(
            columns=["Universe", "Date", "Ticker", "Return", "Prev_Price", "Price"]
        )

    stacked = rets.where(mask).stack().reset_index()
    stacked.columns = ["Date", "Ticker", "Return"]
    stacked["Universe"] = universe_label
    stacked["Prev_Price"] = [
        prev_px.at[r["Date"], r["Ticker"]] for _, r in stacked.iterrows()
    ]
    stacked["Price"] = [
        sub.at[r["Date"], r["Ticker"]] for _, r in stacked.iterrows()
    ]
    stacked = stacked[
        ["Universe", "Date", "Ticker", "Return", "Prev_Price", "Price"]
    ].sort_values("Return", ascending=False).reset_index(drop=True)
    return stacked


# =============================================================================
# NETTOYAGE INDIVIDUEL DE CHAQUE ONGLET
# =============================================================================

def _clean_index_sheet(rows: List[Tuple[Any, ...]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Onglet ``Index`` :
    - Sépare les deux paires de colonnes (SPX Index et SXXP Index).
    - Convertit les dates en datetime et trie en ordre croissant
      (l'onglet brut est décroissant : 2022 → 2010).
    - Vérifie l'absence de doublons et de valeurs manquantes.
    """
    data_rows = rows[1:]
    spx_df = pd.DataFrame(
        [(r[0], r[1]) for r in data_rows if r[0] is not None or r[1] is not None],
        columns=["Date", "SPX"],
    )
    sxxp_df = pd.DataFrame(
        [(r[2], r[3]) for r in data_rows if r[2] is not None or r[3] is not None],
        columns=["Date", "SXXP"],
    )

    spx_df["Date"] = pd.to_datetime(spx_df["Date"])
    spx_df["SPX"] = pd.to_numeric(spx_df["SPX"], errors="coerce")
    sxxp_df["Date"] = pd.to_datetime(sxxp_df["Date"])
    sxxp_df["SXXP"] = pd.to_numeric(sxxp_df["SXXP"], errors="coerce")

    was_desc_spx = bool(spx_df["Date"].is_monotonic_decreasing)
    was_desc_sxxp = bool(sxxp_df["Date"].is_monotonic_decreasing)

    spx_series = (
        spx_df.sort_values("Date").set_index("Date")["SPX"].rename("SPX Index")
    )
    sxxp_series = (
        sxxp_df.sort_values("Date").set_index("Date")["SXXP"].rename("SXXP Index")
    )

    combined = pd.concat([spx_series, sxxp_series], axis=1).sort_index()

    audit = {
        "spx_rows": len(spx_series),
        "sxxp_rows": len(sxxp_series),
        "spx_was_descending": was_desc_spx,
        "sxxp_was_descending": was_desc_sxxp,
        "spx_duplicates": int(spx_series.index.duplicated().sum()),
        "sxxp_duplicates": int(sxxp_series.index.duplicated().sum()),
        "spx_missing": int(spx_series.isna().sum()),
        "sxxp_missing": int(sxxp_series.isna().sum()),
        "spx_date_range": (str(spx_series.index.min().date()), str(spx_series.index.max().date())),
        "sxxp_date_range": (str(sxxp_series.index.min().date()), str(sxxp_series.index.max().date())),
    }
    benchmarks = {"SPX": spx_series, "SXXP": sxxp_series, "combined": combined}
    return benchmarks, audit


def _clean_forex_sheet(rows: List[Tuple[Any, ...]]) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Onglet ``Forex`` :
    - Déjà trié en ordre croissant, 0 doublon, 0 manquant, tous jours calendaires.
    - Place la colonne de dates en index datetime pour permettre des jointures
      immédiates avec n'importe quel calendrier boursier (surtout EURUSD).
    """
    header = list(rows[0])
    fx_cols = [str(c).strip() for c in header[2:]]
    data_rows = rows[1:]

    df = pd.DataFrame(
        [[r[1]] + list(r[2 : 2 + len(fx_cols)]) for r in data_rows if r[1] is not None],
        columns=["Date"] + fx_cols,
    )
    df["Date"] = pd.to_datetime(df["Date"])
    for c in fx_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce")

    df = df.sort_values("Date").set_index("Date")
    gaps = df.index.to_series().diff().dropna().value_counts().to_dict()
    is_daily_calendar = (len(gaps) == 1 and pd.Timedelta(days=1) in gaps)

    audit = {
        "rows": len(df),
        "pairs": fx_cols,
        "date_range": (str(df.index.min().date()), str(df.index.max().date())),
        "duplicates": int(df.index.duplicated().sum()),
        "missing_total": int(df.isna().sum().sum()),
        "is_complete_calendar_daily": is_daily_calendar,
    }
    return df, audit


def _clean_members_sheet(rows: List[Tuple[Any, ...]]) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Onglet ``Members`` :
    - Sépare les deux blocs côte à côte (SPX : 503 titres ; SXXP : 600 titres).
    - Harmonise les noms de colonnes (Ticker, NAME, BICS_1..BICS_4).
    - Empile en une table de référence unique (1 103 lignes) avec Universe et
      Native_Currency.
    """
    std_cols = ["Ticker", "NAME", "BICS_1", "BICS_2", "BICS_3", "BICS_4"]
    data_rows = rows[1:]

    spx_rows = [list(r[0:6]) for r in data_rows if r[0] is not None]
    sxxp_rows = [list(r[7:13]) for r in data_rows if len(r) >= 13 and r[7] is not None]

    spx_mem = pd.DataFrame(spx_rows, columns=std_cols)
    spx_mem["Universe"] = "SPX"
    spx_mem["Native_Currency"] = "USD"

    sxxp_mem = pd.DataFrame(sxxp_rows, columns=std_cols)
    sxxp_mem["Universe"] = "SXXP"
    sxxp_mem["Native_Currency"] = "EUR"

    members = pd.concat([spx_mem, sxxp_mem], ignore_index=True)

    # Comptage des espaces parasites avant strip()
    raw_ws_tickers = int((members["Ticker"].astype(str) != members["Ticker"].astype(str).str.strip()).sum())
    for c in std_cols:
        members[c] = members[c].astype(str).str.strip()
        members.loc[members[c].isin(["None", "nan", "#N/A", "#N/A N/A", ""]), c] = np.nan

    bics_cols = ["BICS_1", "BICS_2", "BICS_3", "BICS_4"]
    audit = {
        "total_members": len(members),
        "spx_count": len(spx_mem),
        "sxxp_count": len(sxxp_mem),
        "unique_tickers": int(members["Ticker"].nunique()),
        "overlap_tickers": len(set(spx_mem["Ticker"]).intersection(set(sxxp_mem["Ticker"]))),
        "whitespace_tickers_detected": raw_ws_tickers,
        "missing_bics": {c: int(members[c].isna().sum()) for c in bics_cols},
        "unique_bics": {c: int(members[c].nunique(dropna=True)) for c in bics_cols},
    }
    return members, audit


def _clean_prices_sheet(
    rows: List[Tuple[Any, ...]],
    universe_label: str,
    ffill_limit: int = 5,
) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """
    Onglets ``SPX_PX_LAST`` et ``SXXP_PX_LAST`` :
    - Conversion numérique (``errors='coerce'``) transformant ``#N/A`` en ``NaN``.
    - Vérification doublons de dates et prix <= 0.
    - Suppression dynamique des séances intégralement à ``NaN`` (ex. 2012-10-29,
      2012-10-30 et 2018-12-05 côté SPX).
    - Forward-fill asymétrique limité (``limit=5``) strictement entre la
      première et la dernière cotation valide de chaque action.
    - Audit des variations journalières extrêmes ``|r| > 50%`` (laissées intactes).
    """
    header = list(rows[0])
    tickers = [str(c).strip() for c in header[2:]]
    data_rows = rows[1:]

    dates = pd.to_datetime([r[1] for r in data_rows])
    matrix = [r[2 : 2 + len(tickers)] for r in data_rows]
    df_raw = pd.DataFrame(matrix, index=dates, columns=tickers)
    df_raw.index.name = "Date"

    # Conversion numérique robuste (#N/A, chaînes vides, erreurs Excel -> NaN)
    df_raw = df_raw.apply(pd.to_numeric, errors="coerce").astype("float64")
    df_raw = df_raw.sort_index()

    dup_dates = int(df_raw.index.duplicated().sum())
    non_positive_count = int((df_raw <= 0).sum().sum())
    raw_na_pct = float(df_raw.isna().mean().mean() * 100.0)

    # Suppression des séances où TOUS les titres sont à NaN (fermetures exceptionnelles)
    all_na_mask = df_raw.isna().all(axis=1)
    dropped_dates = [str(d.date()) for d in df_raw.index[all_na_mask]]
    df_nodrop = df_raw.loc[~all_na_mask].copy()

    # Forward-fill interne uniquement (préserve pré-IPO et post-radiation)
    df_clean, ffill_stats = _apply_internal_ffill(df_nodrop, limit=ffill_limit)

    # Audit des variations extrêmes |r| > 50% sur 2010-04-01 -> 2021-12-31
    # (calculé sur la série avant ffill ET après ffill pour transparence totale)
    extreme_raw = _detect_extreme_returns(
        df_nodrop, universe_label, "2010-04-01", "2021-12-31", threshold=0.50
    )
    extreme_clean = _detect_extreme_returns(
        df_clean, universe_label, "2010-04-01", "2021-12-31", threshold=0.50
    )

    # Statistiques de NaN internes sur la fenêtre projet 2010-04-01 -> 2021-12-31
    sub_win = df_nodrop.loc["2010-04-01":"2021-12-31"]
    _, ffill_stats_win = _apply_internal_ffill(sub_win, limit=ffill_limit)

    audit = {
        "shape_raw": df_raw.shape,
        "shape_clean": df_clean.shape,
        "date_range": (str(df_clean.index.min().date()), str(df_clean.index.max().date())),
        "duplicate_dates": dup_dates,
        "non_positive_prices": non_positive_count,
        "raw_missing_pct_global": round(raw_na_pct, 2),
        "all_nan_dates_dropped": dropped_dates,
        "ffill_limit": ffill_limit,
        "ffill_stats_full_sample": ffill_stats,
        "ffill_stats_2010_2021": ffill_stats_win,
        "extreme_moves_raw_count": len(extreme_raw),
        "extreme_moves_after_ffill_count": len(extreme_clean),
        "extreme_moves_raw": extreme_raw,
        "extreme_moves_after_ffill": extreme_clean,
    }
    return df_clean, df_nodrop, audit


def _clean_qualitativ_sheet(
    rows: List[Tuple[Any, ...]],
    year: int,
    members: pd.DataFrame,
    prices_spx: pd.DataFrame,
    prices_sxxp: pd.DataFrame,
    forex: pd.DataFrame,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """
    Onglets ``Qualitativ_2018``, ``Qualitativ_2019`` et ``Qualitativ_2020`` :
    - Conversion numérique robuste (attrape cellules vides ET chaînes
      ``#N/A Field Not Applicable`` sur PE_RATIO et PX_TO_BOOK_RATIO).
    - Fusion gauche avec ``members`` (1 103 titres) avec drapeau ``IN_QUALITATIV``
      (documente explicitement l'absence de ``A UN`` dans les 3 onglets).
    - Conservation de ``CUR_MKT_CAP_RAW`` (non homogène, à ne pas utiliser brute)
      et reconstruction de la capitalisation homogène :
      ``MKT_CAP_RECON_M_NATIVE = EQY_SH_OUT × PX_LAST_SERIES_NATIVE`` (en millions),
      convertie en EUR et USD via ``EURUSD`` à la date exacte du snapshot.
    - Mapping des 25 codes Bloomberg ``COUNTRY`` vers FR et EN.
    - **Aucune winsorisation** sur ``PE_RATIO`` et ``PX_TO_BOOK_RATIO``.
    """
    header = list(rows[0])
    snapshot_date = pd.Timestamp(header[0]).normalize()
    cols = ["Ticker"] + [str(c).strip() for c in header[1:]]

    df = pd.DataFrame([list(r[: len(cols)]) for r in rows[1:] if r[0] is not None], columns=cols)
    df["Ticker"] = df["Ticker"].astype(str).str.strip()

    # Comptage des chaînes littérales '#N/A' avant conversion numérique
    literal_na_counts: Dict[str, int] = {}
    for c in QUAL_NUMERIC_COLS:
        if c in df.columns:
            m_str_na = df[c].astype(str).str.contains("#N/A", na=False)
            if m_str_na.any():
                literal_na_counts[c] = int(m_str_na.sum())
            df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")

    # Nettoyage des colonnes catégorielles
    for c in ("COUNTRY", "DVD_FREQ"):
        if c in df.columns:
            df[c] = df[c].astype(str).str.strip()
            df.loc[df[c].isin(["None", "nan", "#N/A", "#N/A N/A", ""]), c] = np.nan

    # Vérification des codes pays non mappés
    unknown_countries = sorted(
        set(df["COUNTRY"].dropna().unique()) - set(COUNTRY_MAP_FR.keys())
    )
    df["COUNTRY_NAME_FR"] = df["COUNTRY"].map(COUNTRY_MAP_FR)
    df["COUNTRY_NAME_EN"] = df["COUNTRY"].map(COUNTRY_MAP_EN)

    # Renommage explicite pour éviter toute confusion d'unités/devises :
    # - CUR_MKT_CAP_RAW : valeur brute hétérogène (2018/2019 en M, 2020 en unités×10⁶ sauf 1COV GY)
    # - PX_LAST_QUAL_LOCAL : prix en devise locale (GBX pence pour Londres !)
    df = df.rename(
        columns={
            "CUR_MKT_CAP": "CUR_MKT_CAP_RAW",
            "PX_LAST": "PX_LAST_QUAL_LOCAL",
        }
    )

    # Diagnostic de la rupture d'échelle de CUR_MKT_CAP_RAW
    mc_check = df["CUR_MKT_CAP_RAW"] / (df["EQY_SH_OUT"] * df["PX_LAST_QUAL_LOCAL"])
    us_ratio_med = float(mc_check.loc[df["COUNTRY"] == "US"].median())
    fr_ratio_med = float(mc_check.loc[df["COUNTRY"] == "FR"].median())
    ge_ratio_med = float(mc_check.loc[df["COUNTRY"] == "GE"].median())
    gb_ratio_med = float(mc_check.loc[df["COUNTRY"] == "GB"].median())

    # Fusion gauche sur la table de référence complète (1 103 titres)
    df["IN_QUALITATIV"] = True
    merged = members.merge(df, on="Ticker", how="left")
    merged["IN_QUALITATIV"] = merged["IN_QUALITATIV"].fillna(False).astype(bool)
    merged["SNAPSHOT_DATE"] = snapshot_date

    missing_from_qual = sorted(
        merged.loc[~merged["IN_QUALITATIV"], "Ticker"].tolist()
    )

    # Récupération du prix homogène (EUR pour SXXP, USD pour SPX) à snapshot_date
    eurusd_snap = float(forex.loc[snapshot_date, "EURUSD"])
    spx_px_snap = (
        prices_spx.loc[snapshot_date]
        if snapshot_date in prices_spx.index
        else prices_spx.loc[:snapshot_date].iloc[-1]
    )
    sxxp_px_snap = (
        prices_sxxp.loc[snapshot_date]
        if snapshot_date in prices_sxxp.index
        else prices_sxxp.loc[:snapshot_date].iloc[-1]
    )
    px_native_map = pd.concat([spx_px_snap, sxxp_px_snap])
    merged["PX_LAST_SERIES_NATIVE"] = merged["Ticker"].map(px_native_map)

    # Reconstruction homogène de la capitalisation boursière en MILLIONS :
    # EQY_SH_OUT est exprimé en millions d'actions, PX_LAST_SERIES_NATIVE en EUR (SXXP) ou USD (SPX)
    merged["MKT_CAP_RECON_M_NATIVE"] = merged["EQY_SH_OUT"] * merged["PX_LAST_SERIES_NATIVE"]
    merged["MKT_CAP_RECON_M_EUR"] = np.where(
        merged["Native_Currency"] == "EUR",
        merged["MKT_CAP_RECON_M_NATIVE"],
        merged["MKT_CAP_RECON_M_NATIVE"] / eurusd_snap,
    )
    merged["MKT_CAP_RECON_M_USD"] = np.where(
        merged["Native_Currency"] == "USD",
        merged["MKT_CAP_RECON_M_NATIVE"],
        merged["MKT_CAP_RECON_M_NATIVE"] * eurusd_snap,
    )

    # Organisation claire des colonnes
    ordered_cols = [
        "Ticker", "NAME", "Universe", "Native_Currency", "IN_QUALITATIV", "SNAPSHOT_DATE",
        "BICS_1", "BICS_2", "BICS_3", "BICS_4",
        "COUNTRY", "COUNTRY_NAME_FR", "COUNTRY_NAME_EN",
        "PX_TO_BOOK_RATIO", "PE_RATIO", "EQY_DVD_YLD_IND", "DVD_FREQ",
        "EQY_SH_OUT", "PX_LAST_SERIES_NATIVE", "PX_LAST_QUAL_LOCAL",
        "MKT_CAP_RECON_M_NATIVE", "MKT_CAP_RECON_M_EUR", "MKT_CAP_RECON_M_USD",
        "CUR_MKT_CAP_RAW",
    ]
    merged = merged[ordered_cols]

    # Audit synthétique
    missing_rates = {
        c: int(merged[c].isna().sum())
        for c in (
            "PX_TO_BOOK_RATIO", "PE_RATIO", "EQY_DVD_YLD_IND", "DVD_FREQ",
            "EQY_SH_OUT", "MKT_CAP_RECON_M_NATIVE", "CUR_MKT_CAP_RAW", "COUNTRY",
        )
    }
    audit = {
        "year": year,
        "snapshot_date": str(snapshot_date.date()),
        "eurusd_at_snapshot": eurusd_snap,
        "raw_rows": len(df),
        "merged_rows": len(merged),
        "duplicates_raw": int(df["Ticker"].duplicated().sum()),
        "missing_tickers_vs_members": missing_from_qual,
        "literal_na_strings_coerced": literal_na_counts,
        "unknown_country_codes": unknown_countries,
        "missing_counts_after_merge": missing_rates,
        "raw_mkt_cap_ratio_mc_over_sh_x_px_median": {
            "US": round(us_ratio_med, 4),
            "FR": round(fr_ratio_med, 4),
            "GE": round(ge_ratio_med, 4),
            "GB": round(gb_ratio_med, 4),
        },
        "winsorized": False,
    }
    return merged, audit


# =============================================================================
# ALIGNEMENT CALENDAIRE ET CONVERSION DE DEVISES
# =============================================================================

def _build_aligned_calendars(
    prices_spx: pd.DataFrame,
    prices_sxxp: pd.DataFrame,
    ffill_limit: int = 5,
) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
    """
    Construit les deux vues multi-marchés demandées sans écraser les calendriers
    natifs (conservés séparément dans ``prices_spx`` et ``prices_sxxp``) :
    - ``prices_common_union`` : union des dates ouvrées US et FR, avec
      ``ffill(limit=ffill_limit)`` strictement interne (préserve pré-IPO et
      post-radiation) pour combler les jours fériés propres à l'autre place.
    - ``prices_common_inter`` : intersection stricte des séances US et FR
      (aucune valeur reportée entre les deux calendriers).
    """
    union_idx = prices_spx.index.union(prices_sxxp.index).sort_values()
    inter_idx = prices_spx.index.intersection(prices_sxxp.index).sort_values()

    combined_raw = pd.concat(
        [prices_spx.reindex(union_idx), prices_sxxp.reindex(union_idx)],
        axis=1,
    )
    prices_common_union, union_ffill_stats = _apply_internal_ffill(
        combined_raw, limit=ffill_limit
    )

    prices_common_inter = pd.concat(
        [prices_spx.loc[inter_idx], prices_sxxp.loc[inter_idx]],
        axis=1,
    )

    audit = {
        "spx_days": len(prices_spx),
        "sxxp_days": len(prices_sxxp),
        "union_days": len(union_idx),
        "intersection_days": len(inter_idx),
        "us_only_days": len(prices_spx.index.difference(prices_sxxp.index)),
        "fr_only_days": len(prices_sxxp.index.difference(prices_spx.index)),
        "union_ffill_stats": union_ffill_stats,
    }
    return prices_common_union, prices_common_inter, audit


def get_fx_rate(
    forex: pd.DataFrame,
    from_ccy: str,
    to_ccy: str,
    dates: Optional[pd.DatetimeIndex] = None,
) -> pd.Series:
    """
    Retourne le facteur multiplicatif permettant de convertir un montant de
    ``from_ccy`` vers ``to_ccy`` (``montant_to = montant_from * rate``).
    Gère les paires directes (ex. ``EURUSD``), inverses (ex. ``USDEUR`` =
    ``1 / EURUSD``) et identiques (``1.0``).
    """
    f_ccy = from_ccy.upper().strip()
    t_ccy = to_ccy.upper().strip()

    idx = forex.index if dates is None else dates
    if f_ccy == t_ccy:
        return pd.Series(1.0, index=idx, name=f"{f_ccy}{t_ccy}")

    direct = f"{f_ccy}{t_ccy}"
    inverse = f"{t_ccy}{f_ccy}"
    if direct in forex.columns:
        rate = forex[direct].reindex(idx)
    elif inverse in forex.columns:
        rate = (1.0 / forex[inverse]).reindex(idx)
    else:
        # Pivot par EUR si paire croisée non listée directement (ex. CAD->USD)
        to_eur = get_fx_rate(forex, f_ccy, "EUR", idx)
        eur_to = get_fx_rate(forex, "EUR", t_ccy, idx)
        rate = to_eur * eur_to

    rate.name = f"{f_ccy}{t_ccy}"
    if rate.isna().any():
        missing_n = int(rate.isna().sum())
        raise ValueError(
            f"Taux de change {direct} manquant pour {missing_n} date(s) demandée(s)."
        )
    return rate


def convert_currency(
    data: Union[pd.Series, pd.DataFrame],
    from_ccy: str,
    to_ccy: str,
    forex: pd.DataFrame,
) -> Union[pd.Series, pd.DataFrame]:
    """Convertit une série ou un DataFrame de prix indexé par date."""
    if from_ccy.upper() == to_ccy.upper():
        return data.copy()
    rate = get_fx_rate(forex, from_ccy, to_ccy, data.index)
    if isinstance(data, pd.Series):
        return data * rate
    return data.mul(rate, axis=0)


def get_aligned_prices(
    data: Dict[str, Any],
    currency: str = "EUR",
    calendar_mode: Literal["union", "intersection"] = "union",
) -> pd.DataFrame:
    """
    Retourne une matrice unique (1 103 titres) exprimée dans la devise cible
    (``EUR``, ``USD``, ``GBP``, ``JPY``, ``CNY`` ou ``CAD``) sur le calendrier
    commun choisi (``'union'`` ou ``'intersection'``).
    """
    target_ccy = currency.upper().strip()
    if target_ccy not in SUPPORTED_CURRENCIES:
        raise ValueError(
            f"Devise non supportée : {currency!r}. Devises disponibles : {SUPPORTED_CURRENCIES}"
        )

    if calendar_mode == "union":
        base = data["prices_common_union"]
    elif calendar_mode == "intersection":
        base = data["prices_common_inter"]
    else:
        raise ValueError("calendar_mode doit être 'union' ou 'intersection'.")

    members = data["members"]
    forex = data["forex"]

    spx_tickers = members.loc[members["Universe"] == "SPX", "Ticker"].tolist()
    sxxp_tickers = members.loc[members["Universe"] == "SXXP", "Ticker"].tolist()

    px_spx_conv = convert_currency(base[spx_tickers], "USD", target_ccy, forex)
    px_sxxp_conv = convert_currency(base[sxxp_tickers], "EUR", target_ccy, forex)
    return pd.concat([px_spx_conv, px_sxxp_conv], axis=1)


def get_eligible_tickers(
    prices: pd.DataFrame,
    start_date: Union[str, pd.Timestamp],
    end_date: Union[str, pd.Timestamp],
    min_coverage: float = 0.90,
) -> List[str]:
    """
    Filtre dynamiquement les titres éligibles sur une fenêtre d'estimation
    donnée : exige au moins ``min_coverage`` (défaut 90 %) de prix valides
    et un prix non nul à la date finale disponible de la fenêtre.
    """
    window = prices.loc[pd.Timestamp(start_date) : pd.Timestamp(end_date)]
    if window.empty:
        return []
    coverage = window.notna().mean(axis=0)
    last_valid = window.iloc[-1].notna()
    eligible = coverage[(coverage >= min_coverage) & last_valid].index.tolist()
    return eligible


# =============================================================================
# AFFICHAGE SYNTHÉTIQUE DE L'AUDIT
# =============================================================================

def print_audit_summary(audit: Dict[str, Any]) -> None:
    """Affiche un compte rendu concis et lisible du nettoyage."""
    idx_a = audit["index"]
    fx_a = audit["forex"]
    mem_a = audit["members"]
    spx_a = audit["prices_spx"]
    sxxp_a = audit["prices_sxxp"]
    cal_a = audit["calendar_alignment"]

    print("=" * 72)
    print("AUDIT DE NETTOYAGE — Data_projets_M1EEF - fige.xlsx")
    print("=" * 72)
    print(
        f"[Index]      SPX={idx_a['spx_rows']} j (trié croissant, été desc={idx_a['spx_was_descending']}) "
        f"| SXXP={idx_a['sxxp_rows']} j | doublons={idx_a['spx_duplicates']+idx_a['sxxp_duplicates']} "
        f"| NaN={idx_a['spx_missing']+idx_a['sxxp_missing']}"
    )
    print(
        f"[Forex]      {fx_a['rows']} j calendaires ({fx_a['date_range'][0]} -> {fx_a['date_range'][1]}) "
        f"| {len(fx_a['pairs'])} paires | doublons={fx_a['duplicates']} | NaN={fx_a['missing_total']} "
        f"| continu={fx_a['is_complete_calendar_daily']}"
    )
    print(
        f"[Members]    {mem_a['total_members']} titres (SPX={mem_a['spx_count']}, SXXP={mem_a['sxxp_count']}) "
        f"| chevauchement={mem_a['overlap_tickers']} | espaces={mem_a['whitespace_tickers_detected']} "
        f"| BICS NaN={sum(mem_a['missing_bics'].values())} "
        f"| match SPX={audit['ticker_match']['spx_exact']} | match SXXP={audit['ticker_match']['sxxp_exact']}"
    )
    for label, pa in [("SPX_PX", spx_a), ("SXXP_PX", sxxp_a)]:
        w = pa["ffill_stats_2010_2021"]
        print(
            f"[{label:7s}]    {pa['shape_raw']} -> {pa['shape_clean']} "
            f"| dates vides suppr.={pa['all_nan_dates_dropped']} "
            f"| prix<=0={pa['non_positive_prices']} | dup={pa['duplicate_dates']}"
        )
        print(
            f"             2010-2021 : NaN internes={w['internal_na_before_ffill']} "
            f"-> {w['internal_na_after_ffill']} ({w['internal_na_filled']} comblés, ffill≤{pa['ffill_limit']}) "
            f"| |r|>50% : {pa['extreme_moves_raw_count']} bruts / {pa['extreme_moves_after_ffill_count']} post-ffill (intacts)"
        )
    print(
        f"[Calendrier] Union={cal_a['union_days']} j (US seuls={cal_a['us_only_days']}, FR seuls={cal_a['fr_only_days']}) "
        f"| Intersection={cal_a['intersection_days']} j"
    )
    for yr in (2018, 2019, 2020):
        qa = audit[f"qualitativ_{yr}"]
        mc = qa["missing_counts_after_merge"]
        print(
            f"[Qual_{yr}]  snap={qa['snapshot_date']} | EURUSD={qa['eurusd_at_snapshot']:.4f} "
            f"| absents={qa['missing_tickers_vs_members']} "
            f"| #N/A texte={qa['literal_na_strings_coerced']} "
            f"| NaN P/E={mc['PE_RATIO']}, P/B={mc['PX_TO_BOOK_RATIO']}, DvdY={mc['EQY_DVD_YLD_IND']} "
            f"| winsorisé={qa['winsorized']}"
        )
        print(
            f"             CUR_MKT_CAP_RAW / (SH×PX) méd. : {qa['raw_mkt_cap_ratio_mc_over_sh_x_px_median']} "
            f"(non utilisée -> MKT_CAP_RECON_M_*)"
        )
    print("=" * 72)


# =============================================================================
# PIPELINE PRINCIPAL
# =============================================================================

def load_clean_data(
    filepath: str = "Data_projets_M1EEF - fige.xlsx",
    ffill_limit: int = 5,
    use_cache: bool = True,
    cache_path: Optional[str] = "data_cache.pkl",
    force_reload: bool = False,
    verbose: bool = True,
) -> Dict[str, Any]:
    """
    Charge, nettoie, aligne et audite intégralement ``Data_projets_M1EEF - fige.xlsx``.

    Paramètres
    ----------
    filepath : str
        Chemin vers le fichier Excel figé.
    ffill_limit : int, défaut 5
        Nombre maximal de séances ouvrées consécutives pour le forward-fill
        strictement interne (0 pour désactiver).
    use_cache : bool, défaut True
        Sauvegarde et réutilise un cache binaire local (``.pkl``) tant que le
        fichier Excel source n'a pas été modifié.
    cache_path : str | None, défaut "data_cache.pkl"
        Emplacement du fichier cache (si ``None``, désactive le cache).
    force_reload : bool, défaut False
        Ignore le cache existant et relance le parsing complet de l'Excel.
    verbose : bool, défaut True
        Affiche le résumé d'audit dans la console.

    Retour
    ------
    dict
        Dictionnaire contenant :
        - ``benchmarks`` : dict (``SPX``, ``SXXP``, ``combined``)
        - ``forex`` : DataFrame journalier calendaire (15 paires)
        - ``members`` : DataFrame unique de 1 103 titres (BICS 1 à 4)
        - ``prices_spx`` : DataFrame calendrier US en USD (nettoyé)
        - ``prices_sxxp`` : DataFrame calendrier FR en EUR (nettoyé)
        - ``prices_spx_unfilled`` : DataFrame SPX sans ffill interne (pour audit)
        - ``prices_sxxp_unfilled`` : DataFrame SXXP sans ffill interne (pour audit)
        - ``prices_common_union`` : DataFrame 1 103 titres (union US/FR, devise native)
        - ``prices_common_inter`` : DataFrame 1 103 titres (intersection US/FR, devise native)
        - ``prices_all_eur`` : DataFrame 1 103 titres en EUR (calendrier union)
        - ``prices_all_usd`` : DataFrame 1 103 titres en USD (calendrier union)
        - ``qualitativ`` : dict ``{2018: df, 2019: df, 2020: df}``
        - ``country_map_fr`` / ``country_map_en`` : mappings des 25 codes Bloomberg
        - ``audit`` : rapport structuré complet (dates supprimées, chocs >50 %, etc.)
    """
    t0 = time.time()
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Fichier introuvable : {filepath}")

    excel_mtime = os.path.getmtime(filepath)
    cache_enabled = use_cache and (cache_path is not None)

    # 1. Tentative de lecture depuis le cache local
    if cache_enabled and not force_reload and os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as f:
                cached = pickle.load(f)
            meta = cached.get("_meta", {})
            if (
                meta.get("schema_version") == _CACHE_SCHEMA_VERSION
                and meta.get("excel_mtime") == excel_mtime
                and meta.get("ffill_limit") == ffill_limit
                and meta.get("filepath_abs") == os.path.abspath(filepath)
            ):
                if verbose:
                    print(
                        f"[Cache] Base nettoyée rechargée depuis {cache_path} "
                        f"en {time.time() - t0:.2f}s."
                    )
                    print_audit_summary(cached["audit"])
                return cached
        except Exception as exc:
            if verbose:
                print(f"[Cache] Cache ignoré ({exc}), rechargement depuis Excel...")

    # 2. Lecture complète de l'Excel via openpyxl read_only
    if verbose:
        print(f"[Excel] Chargement de {filepath} (read_only)...")
    wb = openpyxl.load_workbook(filepath, read_only=True, data_only=True)
    expected_sheets = [
        "Index", "Forex", "Members", "SXXP_PX_LAST", "SPX_PX_LAST",
        "Qualitativ_2018", "Qualitativ_2019", "Qualitativ_2020",
    ]
    missing_sheets = [s for s in expected_sheets if s not in wb.sheetnames]
    if missing_sheets:
        wb.close()
        raise ValueError(f"Onglet(s) manquant(s) dans le classeur : {missing_sheets}")

    raw_sheets = {s: _read_sheet_fast(wb, s) for s in expected_sheets}
    wb.close()

    # 3. Nettoyage de chaque onglet
    benchmarks, idx_audit = _clean_index_sheet(raw_sheets["Index"])
    forex, fx_audit = _clean_forex_sheet(raw_sheets["Forex"])
    members, mem_audit = _clean_members_sheet(raw_sheets["Members"])

    prices_spx, prices_spx_unfilled, spx_audit = _clean_prices_sheet(
        raw_sheets["SPX_PX_LAST"], universe_label="SPX", ffill_limit=ffill_limit
    )
    prices_sxxp, prices_sxxp_unfilled, sxxp_audit = _clean_prices_sheet(
        raw_sheets["SXXP_PX_LAST"], universe_label="SXXP", ffill_limit=ffill_limit
    )

    # Contrôle d'alignement à 100 % entre Members et les colonnes de prix
    spx_mem_set = set(members.loc[members["Universe"] == "SPX", "Ticker"])
    sxxp_mem_set = set(members.loc[members["Universe"] == "SXXP", "Ticker"])
    spx_px_set = set(prices_spx.columns)
    sxxp_px_set = set(prices_sxxp.columns)
    ticker_match_audit = {
        "spx_exact": spx_mem_set == spx_px_set,
        "sxxp_exact": sxxp_mem_set == sxxp_px_set,
        "spx_diff": sorted(spx_mem_set ^ spx_px_set),
        "sxxp_diff": sorted(sxxp_mem_set ^ sxxp_px_set),
    }

    # 4. Alignement des calendriers FR / US (sans écraser les originaux)
    prices_common_union, prices_common_inter, cal_audit = _build_aligned_calendars(
        prices_spx, prices_sxxp, ffill_limit=ffill_limit
    )

    # 5. Nettoyage des onglets qualitatifs (2018, 2019, 2020)
    qualitativ: Dict[int, pd.DataFrame] = {}
    qual_audits: Dict[str, Dict[str, Any]] = {}
    for yr in (2018, 2019, 2020):
        q_df, q_audit = _clean_qualitativ_sheet(
            raw_sheets[f"Qualitativ_{yr}"],
            year=yr,
            members=members,
            prices_spx=prices_spx,
            prices_sxxp=prices_sxxp,
            forex=forex,
        )
        qualitativ[yr] = q_df
        qual_audits[f"qualitativ_{yr}"] = q_audit

    audit: Dict[str, Any] = {
        "index": idx_audit,
        "forex": fx_audit,
        "members": mem_audit,
        "ticker_match": ticker_match_audit,
        "prices_spx": spx_audit,
        "prices_sxxp": sxxp_audit,
        "calendar_alignment": cal_audit,
        **qual_audits,
    }

    result: Dict[str, Any] = {
        "benchmarks": benchmarks,
        "forex": forex,
        "members": members,
        "prices_spx": prices_spx,
        "prices_sxxp": prices_sxxp,
        "prices_spx_unfilled": prices_spx_unfilled,
        "prices_sxxp_unfilled": prices_sxxp_unfilled,
        "prices_common_union": prices_common_union,
        "prices_common_inter": prices_common_inter,
        "qualitativ": qualitativ,
        "country_map_fr": COUNTRY_MAP_FR,
        "country_map_en": COUNTRY_MAP_EN,
        "audit": audit,
        "_meta": {
            "schema_version": _CACHE_SCHEMA_VERSION,
            "filepath_abs": os.path.abspath(filepath),
            "excel_mtime": excel_mtime,
            "ffill_limit": ffill_limit,
        },
    }

    # Pré-calcul pratique des deux matrices globales en EUR et USD (calendrier union)
    result["prices_all_eur"] = get_aligned_prices(result, currency="EUR", calendar_mode="union")
    result["prices_all_usd"] = get_aligned_prices(result, currency="USD", calendar_mode="union")

    # 6. Sauvegarde en cache local pour les rechargements suivants
    if cache_enabled:
        try:
            with open(cache_path, "wb") as f:
                pickle.dump(result, f, protocol=pickle.HIGHEST_PROTOCOL)
            if verbose:
                print(f"[Cache] Sauvegardé dans {cache_path}.")
        except Exception as exc:
            if verbose:
                print(f"[Cache] Impossible de sauvegarder le cache ({exc}).")

    if verbose:
        print(f"[OK] Nettoyage complet terminé en {time.time() - t0:.2f}s.")
        print_audit_summary(audit)

    return result


# =============================================================================
# POINT D'ENTRÉE POUR VÉRIFICATION EN LIGNE DE COMMANDE
# =============================================================================

if __name__ == "__main__":
    data = load_clean_data("Data_projets_M1EEF - fige.xlsx", force_reload=True, verbose=True)

    print("\n--- Aperçu des variations extrêmes |r| > 50% (2010-04 -> 2021-12, laissées intactes) ---")
    ext_spx = data["audit"]["prices_spx"]["extreme_moves_after_ffill"]
    ext_sxxp = data["audit"]["prices_sxxp"]["extreme_moves_after_ffill"]
    print(f"SPX ({len(ext_spx)} occurrences) :")
    print(ext_spx.to_string(index=False))
    print(f"\nSXXP ({len(ext_sxxp)} occurrences) :")
    print(ext_sxxp.to_string(index=False))

    print("\n--- Vérification reconstruction MKT_CAP vs CUR_MKT_CAP_RAW (exemples 2020) ---")
    q20 = data["qualitativ"][2020]
    sample_t = ["1COV GY", "A2A IM", "AAL LN", "AAPL UW", "A UN"]
    cols_show = [
        "Ticker", "IN_QUALITATIV", "COUNTRY_NAME_FR", "EQY_SH_OUT",
        "PX_LAST_SERIES_NATIVE", "MKT_CAP_RECON_M_EUR", "CUR_MKT_CAP_RAW",
    ]
    print(q20[q20["Ticker"].isin(sample_t)][cols_show].to_string(index=False))
