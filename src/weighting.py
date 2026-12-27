"""Sélection des titres et schémas de pondération."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data_loader import MarketData
from .factors import realized_vol


# =========================================================================== sélection
def select(scores: pd.Series, *, n: int | None = None, pct: float | None = None,
           min_n: int = 15, groups: pd.Series | None = None,
           previous: pd.Index | None = None, buffer: float | None = None) -> pd.Index:
    """Retient les meilleurs scores.

    n        : nombre fixe de titres, ou
    pct      : part de l'univers (0.2 = les 20 % meilleurs), avec au moins `min_n` titres.
               Un pourcentage s'adapte aux univers filtrés étroits (une soixantaine de
               valeurs tech US) où un nombre fixe n'aurait plus de sens.
    groups   : si donné, la sélection se fait à l'intérieur de chaque groupe (sélection
               neutre par secteur pour la Value).
    previous, buffer : règle de tampon. Un titre déjà dans l'indice y reste tant que son
               rang reste dans les k × (1 + buffer) meilleurs ; on complète ensuite avec
               les meilleurs nouveaux. Cela réduit la rotation sans changer l'exposition
               au style (pratique des fournisseurs d'indices).
    """
    scores = scores.dropna().sort_values(ascending=False)
    if groups is not None:
        g = groups.reindex(scores.index)
        picked = [select(s, n=n, pct=pct, min_n=1, previous=previous, buffer=buffer)
                  for _, s in scores.groupby(g)]
        return pd.Index(np.concatenate([p.values for p in picked])) if picked else pd.Index([])

    total = len(scores)
    k = n if n is not None else max(min_n, int(round(pct * total)))
    k = min(k, total)
    chosen = scores.index[:k]
    if previous is not None and buffer:
        k_buf = min(total, int(round(k * (1 + buffer))))
        prev = set(previous)
        stay = [t for t in scores.index[:k_buf] if t in prev][:k]
        newcomers = [t for t in scores.index if t not in stay][: max(0, k - len(stay))]
        chosen = pd.Index(list(stay) + newcomers)
    return chosen


# =========================================================================== capitalisations
def market_cap_eur(md: MarketData, date: pd.Timestamp, tickers: pd.Index) -> tuple[pd.Series, bool]:
    """Capitalisation boursière en millions d'EUR à `date`.

    À partir du 28/12/2018 : capitalisation Bloomberg du dernier jeu qualitatif, convertie
    en EUR, puis actualisée par la variation de prix depuis cette date.
    Avant 2018 (dates de calibration) : aucune capitalisation n'est fournie. On la
    reconstitue par nombre d'actions × prix, avec le nombre d'actions implicite du
    28/12/2018. Cette approximation suppose un nombre d'actions constant (rachats et
    émissions ignorés) ; elle n'est utilisée que pour la calibration. Retourne aussi un
    booléen indiquant si l'approximation a été utilisée.
    """
    px_eur = md.prices_in("EUR")
    f_now = md.fundamentals_at(date)
    approx = f_now.empty
    f = f_now if not approx else md.fundamentals_at(md.fundamentals["date"].min())
    ref_date = md.trading_day(f["date"].iloc[0])
    ref_mcap = f["mcap_eur_m"].reindex(tickers)
    drift = px_eur.loc[md.trading_day(date), tickers] / px_eur.loc[ref_date, tickers]
    return (ref_mcap * drift).dropna(), approx


# =========================================================================== pondération
def cap_weights(raw: pd.Series, cap: float | None) -> pd.Series:
    """Normalise des poids positifs et plafonne chaque titre à `cap`.

    Plafonnement itératif : l'excédent des titres au plafond est redistribué aux autres au
    prorata de leur poids, jusqu'à ce qu'aucun ne dépasse. Si le plafond est impossible à
    tenir (moins de 1/cap titres), on revient à l'équipondération.
    """
    w = raw.clip(lower=0).dropna()
    w = w / w.sum()
    if cap is None or cap * len(w) < 1:
        return w if cap is None else pd.Series(1 / len(w), index=w.index)
    for _ in range(100):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = (w[over] - cap).sum()
        w[over] = cap
        free = ~over & (w < cap)
        w[free] += excess * w[free] / w[free].sum()
    return w


def compute_weights(md: MarketData, date: pd.Timestamp, selected: pd.Index, *,
                    method: str = "equal", scores: pd.Series | None = None,
                    cap: float | None = 0.05, vol_window: int = 246) -> pd.Series:
    """Poids des titres retenus.

    equal     : 1/N ; simple, robuste, ne dépend d'aucune estimation.
    cap       : capitalisation ; représente le marché investissable.
    cap_score : capitalisation × score positif (score - min + 1) : incline vers le style tout
                en gardant la capacité d'un indice capitalisé (méthode des indices MSCI
                pondérés par le score).
    score     : score positif seul.
    inv_vol   : 1 / volatilité ; méthode de l'indice S&P 500 Low Volatility.
    """
    if method == "equal":
        raw = pd.Series(1.0, index=selected)
    elif method in ("cap", "cap_score"):
        raw, _ = market_cap_eur(md, date, selected)
        if method == "cap_score":
            s = scores.reindex(raw.index)
            raw = raw * (s - s.min() + 1)
    elif method == "score":
        s = scores.reindex(selected)
        raw = s - s.min() + 1
    elif method == "inv_vol":
        raw = 1 / realized_vol(md, date, selected, vol_window)
    else:
        raise ValueError(f"Pondération inconnue : {method}")
    return cap_weights(raw.replace([np.inf, -np.inf], np.nan).dropna(), cap)
