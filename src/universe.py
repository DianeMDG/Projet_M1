"""Univers éligible d'un indice à une date donnée.

C'est ici que se règlent les dimensions géographique et sectorielle : région, liste de
pays et secteurs BICS sont de simples arguments. Un indice géographique ou sectoriel
n'est donc pas un code à part, c'est un filtre appliqué au même moteur.
"""
from __future__ import annotations

from typing import Iterable

import pandas as pd

from .data_loader import MarketData

# Lignes secondaires d'une même société : les garder doublerait le poids de l'entreprise.
# Alphabet, News Corp et Fox ont deux classes d'actions dans le S&P 500 ; on garde la classe A.
SECONDARY_SHARE_CLASSES = ["GOOG UW", "NWS UW", "FOX UW"]
# Linde est membre des deux indices (cotations New York et Francfort) : dans un univers
# global, on ne garde que la ligne US, la plus liquide.
CROSS_LISTED_DUPLICATES = {"LIN GY": "LIN UN"}

REGIONS = {"global": ["US", "Europe"], "us": ["US"], "europe": ["Europe"]}


def static_country(md: MarketData) -> pd.Series:
    """Pays de domicile de chaque titre.

    Le pays n'est donné que dans les onglets qualitatifs (2018 à 2020). Le domicile change
    très rarement : on le traite comme un attribut fixe, comme la classification BICS,
    ce qui permet de filtrer par pays aussi pour les dates de calibration antérieures à 2018.
    On prend la première valeur connue.
    """
    f = md.fundamentals.sort_values("date")
    return f.dropna(subset=["country"]).groupby("ticker")["country"].first()


def eligible_universe(md: MarketData, date: pd.Timestamp, *, region: str = "global",
                      countries: Iterable[str] | None = None,
                      exclude_countries: Iterable[str] | None = None,
                      sectors: Iterable[str] | None = None,
                      exclude_sectors: Iterable[str] | None = None,
                      min_history: int = 252, lookback: int = 252,
                      max_missing: float = 0.10) -> pd.Index:
    """Tickers éligibles à la date `date`, avec les seules informations connues à cette date.

    Filtres, dans l'ordre :
      1. région (« global », « us », « europe ») ;
      2. pays de domicile (codes Bloomberg : US, GB, FR, GE, SZ, SW, NE, DE, SP, IT...) ;
      3. secteurs BICS niveau 1 (« Technology », « Health Care », « Financials »...) ;
      4. une seule ligne par société (classes d'actions multiples, double cotation) ;
      5. données de prix suffisantes : un prix à `date`, au moins `min_history` cotations,
         et moins de `max_missing` de valeurs manquantes sur les `lookback` dernières séances.
         Le 5 écarte les titres pas encore cotés et ceux dont l'historique est trop court
         pour calculer un momentum ou une volatilité fiables.
    """
    date = md.trading_day(date)
    m = md.members
    keep = m.index[m["region"].isin(REGIONS[region.lower()])]

    if countries is not None or exclude_countries is not None:
        ctry = static_country(md).reindex(keep)
        if countries is not None:
            keep = keep[ctry.isin(list(countries)).values]
        if exclude_countries is not None:
            keep = keep[~ctry.reindex(keep).isin(list(exclude_countries)).values]
    if sectors is not None:
        keep = keep[m.loc[keep, "bics1"].isin(list(sectors)).values]
    if exclude_sectors is not None:
        keep = keep[~m.loc[keep, "bics1"].isin(list(exclude_sectors)).values]

    keep = keep.difference(SECONDARY_SHARE_CLASSES)
    if region.lower() == "global":
        keep = keep.difference(list(CROSS_LISTED_DUPLICATES))

    px = md.prices.loc[:date, keep]
    window = px.iloc[-max(lookback, min_history):]
    ok = (px.iloc[-1].notna()
          & (px.notna().sum() >= min_history)
          & (window.iloc[-lookback:].isna().mean() <= max_missing))
    return keep[ok.reindex(keep).fillna(False).values]
