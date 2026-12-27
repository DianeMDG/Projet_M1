"""Fonctions de score des styles.

Toutes ont la même signature :

    score(md, date, universe, **params) -> pd.Series   (index = tickers, plus grand = meilleur)

et n'utilisent que des données connues à `date`. Ajouter un style revient à écrire une
fonction de ce type et à la passer au moteur.

Les prix utilisés sont ceux de l'onglet d'origine de chaque titre (USD pour le S&P 500,
EUR pour le Stoxx 600, y compris les titres britanniques, suisses ou nordiques que le fichier
fournit déjà convertis en EUR) : la sélection ne dépend donc pas de la devise dans laquelle on
exprime l'indice.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data_loader import MarketData

from .config import MONTH, YEAR   # séances par mois et par an sur le calendrier commun


def _n(months: float) -> int:
    return int(round(months * MONTH))


# =========================================================================== outils
def zscore(x: pd.Series, clip: float | None = 3.0) -> pd.Series:
    """z = (x - moyenne) / écart-type, borné à ±clip.

    Le z-score met des mesures d'unités différentes sur une même échelle sans unité, ce qui
    permet de les additionner. La borne limite le poids d'une donnée aberrante (pratique MSCI).
    """
    z = (x - x.mean()) / x.std()
    return z.clip(-clip, clip) if clip is not None else z


def group_zscore(x: pd.Series, groups: pd.Series, clip: float | None = 3.0,
                 min_group: int = 5, fallback: pd.Series | None = None) -> pd.Series:
    """z-score calculé à l'intérieur de chaque groupe (secteur, région...).

    Un groupe trop petit (< min_group titres) n'a pas d'écart-type fiable : ses titres sont
    alors comparés à l'intérieur du groupe de repli `fallback` (par exemple la région seule).
    """
    x = x.dropna()
    groups = groups.reindex(x.index)
    sizes = groups.map(groups.value_counts())
    if fallback is not None:
        groups = groups.where(sizes >= min_group, "fallback_" + fallback.reindex(x.index).astype(str))
    return x.groupby(groups).transform(lambda s: zscore(s, clip) if len(s) > 1 else s * 0.0)


def realized_vol(md: MarketData, date: pd.Timestamp, universe: pd.Index,
                 window: int = YEAR) -> pd.Series:
    """Volatilité annualisée des rendements quotidiens sur les `window` dernières séances."""
    px = md.prices.loc[:date, universe].iloc[-(window + 1):]
    rets = px.pct_change(fill_method=None).iloc[1:]
    return rets.std() * np.sqrt(YEAR)


# =========================================================================== momentum
def momentum_score(md: MarketData, date: pd.Timestamp, universe: pd.Index, *,
                   horizons: tuple[int, ...] = (6, 12), skip_months: int = 1,
                   vol_window: int = YEAR, clip: float = 3.0) -> pd.Series:
    """Momentum ajusté du risque, dans l'esprit de la méthodologie MSCI Momentum.

    Pour chaque horizon h (en mois) :
        rendement_h = P(t - skip) / P(t - skip - h) - 1      (le dernier mois est exclu)
        ajusté_h    = rendement_h / volatilité annualisée
    puis z-score de chaque horizon, moyenne des horizons, borne à ±3.

    * On exclut le dernier mois : à un mois, les actions tendent à se retourner
      (retournement de court terme), effet opposé à celui qu'on veut capter.
    * On divise par la volatilité : sinon le classement retient surtout les titres les plus
      volatils. Classer par une sorte de Sharpe individuel récompense une hausse régulière
      et réduit les krachs du momentum (Barroso et Santa-Clara, 2015).
    MSCI calcule la volatilité sur 3 ans de rendements hebdomadaires ; nos prix commencent
    en avril 2010, donc on prend par défaut un an de rendements quotidiens (paramètre).
    """
    px = md.prices.loc[:date, universe]
    vol = realized_vol(md, date, universe, vol_window)
    end = px.iloc[-(1 + _n(skip_months))] if skip_months else px.iloc[-1]
    zs = []
    for h in horizons:
        n = _n(skip_months + h)
        if len(px) <= n:
            continue
        start = px.iloc[-(1 + n)]
        ret = end / start - 1
        zs.append(zscore((ret / vol).replace([np.inf, -np.inf], np.nan).dropna(), clip))
    if not zs:
        return pd.Series(dtype=float)
    return zscore(pd.concat(zs, axis=1).mean(axis=1), clip).rename("momentum")


# =========================================================================== low volatility
def low_vol_score(md: MarketData, date: pd.Timestamp, universe: pd.Index, *,
                  window: int = YEAR) -> pd.Series:
    """Score Low Volatility = - volatilité annualisée (plus grand = moins volatil).

    La volatilité historique est directement le critère du style : c'est la mesure la plus
    simple et la plus transparente, celle de l'indice S&P 500 Low Volatility.
    """
    return (-realized_vol(md, date, universe, window)).dropna().rename("low_vol")


# =========================================================================== value
def value_score(md: MarketData, date: pd.Timestamp, universe: pd.Index, *,
                metrics: tuple[str, ...] = ("BP", "EP", "DY"), neutralize: str = "sector_region",
                min_metrics: int = 2, clip: float = 3.0) -> pd.Series:
    """Value composite neutre par secteur et par région.

    * Ratios inversés (B/P, E/P, rendement du dividende) : continus quand le dénominateur
      tend vers 0, et « grand = bon marché » pour les trois.
    * z-score de chaque ratio à l'intérieur de chaque couple secteur BICS 1 × région :
      une banque se traite structurellement à un P/B bien plus bas qu'un éditeur de
      logiciels ; sans neutralisation, l'indice ne serait qu'un pari sectoriel. La région
      tient compte des niveaux de valorisation différents entre US et Europe.
    * Score = moyenne des z-scores disponibles, à condition d'en avoir au moins
      `min_metrics` (un E/P manque quand le bénéfice est négatif).
    Les données qualitatives n'existent qu'à partir du 28/12/2018 : avant, le score est vide.
    """
    f = md.fundamentals_at(date).reindex(universe)
    if f.empty or f[list(metrics)].isna().all().all():
        return pd.Series(dtype=float)
    m = md.members.reindex(universe)
    if neutralize == "sector_region":
        groups = m["bics1"].astype(str) + " | " + m["region"].astype(str)
    elif neutralize == "sector":
        groups = m["bics1"].astype(str)
    else:
        groups = pd.Series("all", index=universe)
    zs = pd.concat({k: group_zscore(f[k], groups, clip, fallback=m["region"]) for k in metrics},
                   axis=1)
    enough = zs.notna().sum(axis=1) >= min_metrics
    return zscore(zs[enough].mean(axis=1), clip).rename("value")


# =========================================================================== filtres
def positive_momentum_filter(md: MarketData, date: pd.Timestamp, universe: pd.Index,
                             months: int = 12, skip_months: int = 1) -> pd.Index:
    """Garde les titres dont le rendement sur `months` mois (hors dernier mois) est positif.

    Utilisé pour la variante Value « sans pièges à valeur » : un titre bon marché dont le
    cours baisse depuis un an est souvent bon marché pour de bonnes raisons. Value et
    momentum étant négativement corrélés (Asness, Moskowitz et Pedersen, 2013), ce filtre
    écarte les pires pièges sans renoncer à la prime de valorisation.
    """
    px = md.prices.loc[:date, universe]
    n = _n(months + skip_months)
    if len(px) <= n:
        return universe
    ret = px.iloc[-(1 + _n(skip_months))] / px.iloc[-(1 + n)] - 1
    return universe[(ret.reindex(universe) > 0).values]


STYLES = {"momentum": momentum_score, "low_vol": low_vol_score, "value": value_score}
