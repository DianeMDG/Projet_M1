"""Suivi d'une période libre et test contre des portefeuilles tirés au hasard.

* `monitor_index` : construit un indice à une date quelconque et le suit jusqu'à une autre,
  avec ou sans rebalancement (exemple de l'énoncé : du 31/12/2018 au 31/12/2021).
* `random_selection_test` : compare un indice à des milliers de paniers qui suivent la même
  règle, mais dont les scores ont été mélangés au hasard entre les titres.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config
from .data_loader import MarketData
from .factors import realized_vol
from .index_engine import IndexResult, IndexSpec, ThematicIndex
from .weighting import market_cap_eur


# =========================================================================== période libre
def monitor_index(md: MarketData, spec: IndexSpec, start, end, rebalance: bool = True,
                  currency: str = config.BASE_CURRENCY, rebal_dates=None) -> IndexResult:
    """Construit l'indice à `start` et le suit jusqu'à `end`.

    rebalance   : True  = la règle est réappliquée aux dates de `rebal_dates` situées
                          strictement entre `start` et `end` ;
                  False = le panier de `start` est conservé tel quel, ses poids dérivent.
    rebal_dates : par défaut, les dates de rebalancement de l'énoncé.
    Une date sans cotation est ramenée au dernier jour commun aux deux marchés.
    """
    start, end = md.trading_day(start), md.trading_day(end)
    if start >= end:
        raise ValueError("`start` doit précéder `end`.")
    dates = [start]
    if rebalance:
        candidates = config.REBAL_DATES if rebal_dates is None else rebal_dates
        dates += [d for d in map(md.trading_day, candidates) if start < d < end]
    return ThematicIndex(spec).run(md, dates, end, currency)


# =========================================================================== hasard
def _cap(w: np.ndarray, cap: float | None) -> np.ndarray:
    """Même plafonnement que `weighting.cap_weights`, en numpy (5 000 tirages à traiter)."""
    w = w / w.sum()
    if cap is None:
        return w
    if cap * len(w) < 1:
        return np.full(len(w), 1 / len(w))
    for _ in range(100):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = (w[over] - cap).sum()
        w[over] = cap
        free = ~over & (w < cap)
        w[free] += excess * w[free] / w[free].sum()
    return w


def _weights_from_scores(score: np.ndarray, groups: list[np.ndarray], sizes: list[int],
                         method: str, cap: float | None, base: np.ndarray) -> np.ndarray:
    """Poids de tous les titres de l'univers (0 si non retenu) pour un vecteur de scores."""
    picked = np.concatenate([g[np.argsort(-score[g], kind="stable")[:k]] for g, k in zip(groups, sizes)])
    raw = base[picked].copy()
    if method == "cap_score":
        s = score[picked]
        ok = ~np.isnan(raw)
        raw = raw * (s - s[ok].min() + 1)
    ok = ~np.isnan(raw)
    w = np.zeros(len(score))
    w[picked[ok]] = _cap(raw[ok], cap)
    return w


def random_selection_test(md: MarketData, result: IndexResult, n_sims: int = 5000,
                          seed: int = 2026) -> dict:
    """Que vaut le classement de l'indice face à un classement au hasard ?

    Pour chaque tirage et à chaque rebalancement, les scores réels sont mélangés entre les
    titres de l'univers, puis on applique la règle de l'indice : même nombre de titres, même
    pondération, même plafond. Pour la Value, le mélange se fait à l'intérieur de chaque
    secteur, puisque l'indice choisit ses titres secteur par secteur. Les tirages ont donc
    le même univers, donc le même biais du survivant en moyenne, et les mêmes dates.

    La règle de tampon du Momentum n'a pas de sens pour un score aléatoire : elle est ignorée
    dans les tirages (l'indice, lui, la garde).

    Renvoie : `sims` (une ligne par tirage), `index` (l'indice lui-même), `summary`.
    `summary` donne la part des tirages battus et la p-valeur unilatérale (1 + k) / (1 + n),
    k étant le nombre de tirages au moins aussi bons que l'indice.
    """
    spec, prices = result.spec, result._prices
    if spec.weighting not in ("equal", "inv_vol", "cap_score", "cap"):
        raise ValueError(f"Pondération non prévue pour ce test : {spec.weighting}")
    rng = np.random.default_rng(seed)
    end = result.level.index[-1]
    paths, level = [np.full((n_sims, 1), 100.0)], np.full((n_sims, 1), 100.0)

    for k, rb in enumerate(result.rebalances):
        stop = result.rebalances[k + 1].date if k + 1 < len(result.rebalances) else end
        sc = rb.scores.dropna()
        tick, score = sc.index, sc.to_numpy()
        if spec.select_within:
            lab = md.members[spec.select_within].reindex(tick).to_numpy()
            groups = [np.flatnonzero(lab == g) for g in pd.unique(lab)]
            sizes = [min(len(g), max(1, int(round(spec.pct * len(g))))) for g in groups]
        else:
            n = spec.n if spec.n is not None else max(spec.min_n, int(round(spec.pct * len(sc))))
            groups, sizes = [np.arange(len(sc))], [min(n, len(sc))]
        if spec.weighting == "equal":
            base = np.ones(len(tick))
        elif spec.weighting == "inv_vol":
            base = (1 / realized_vol(md, rb.date, tick, spec.vol_window)).reindex(tick).to_numpy()
        else:
            base = market_cap_eur(md, rb.date, tick)[0].reindex(tick).to_numpy()

        W = np.empty((n_sims, len(tick)))
        for i in range(n_sims):
            s = score.copy()
            for g in groups:
                s[g] = rng.permutation(score[g])
            W[i] = _weights_from_scores(s, groups, sizes, spec.weighting, spec.cap, base)

        px = prices[tick].loc[rb.date:stop].ffill()
        rel = (px / px.iloc[0]).to_numpy()[1:]                 # jours × titres
        path = level * (W @ np.nan_to_num(rel).T)              # tirages × jours
        paths.append(path)
        level = path[:, -1:]

    L = np.hstack(paths)
    sims = _stats(L, result.level.index)
    own = _stats(result.level.to_numpy()[None, :], result.level.index).iloc[0]
    better = {"Performance totale": 1, "Volatilité": -1, "Sharpe": 1, "Max drawdown": 1}  # -1 : plus bas = mieux
    summary = pd.DataFrame({c: {
        "indice": own[c], "médiane des tirages": sims[c].median(),
        "5e centile": sims[c].quantile(.05), "95e centile": sims[c].quantile(.95),
        "tirages battus": (sg * own[c] > sg * sims[c]).mean(),
        "p-valeur": (1 + (sg * sims[c] >= sg * own[c]).sum()) / (1 + n_sims),
    } for c, sg in better.items()}).T
    return {"name": result.name, "sims": sims, "index": own, "summary": summary, "n_sims": n_sims}


def _stats(levels: np.ndarray, dates: pd.DatetimeIndex) -> pd.DataFrame:
    """Mêmes définitions que `metrics`, pour une matrice tirages × jours."""
    years = (dates[-1] - dates[0]).days / 365.25
    total = levels[:, -1] / levels[:, 0] - 1
    ann = (1 + total) ** (1 / years) - 1 - config.RISK_FREE_RATE
    vol = (levels[:, 1:] / levels[:, :-1] - 1).std(axis=1, ddof=1) * np.sqrt(config.TRADING_DAYS)
    mdd = (levels / np.maximum.accumulate(levels, axis=1) - 1).min(axis=1)
    return pd.DataFrame({"Performance totale": total, "Volatilité": vol, "Sharpe": ann / vol,
                         "Max drawdown": mdd})
