"""Indicateurs de risque et de performance.

Une seule fonction de rapport, `performance_report`, appliquée à n'importe quelle période :
calibration 2011-2018 comme test 2019-2021, année par année ou sur toute la période.
Toutes les mesures partent des niveaux quotidiens (base 100).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import config

T = config.TRADING_DAYS


def _rets(level: pd.Series) -> pd.Series:
    return level.pct_change().dropna()


def total_return(level: pd.Series) -> float:
    return level.iloc[-1] / level.iloc[0] - 1


def annualized_return(level: pd.Series) -> float:
    """Taux de croissance annuel composé, sur le nombre réel d'années calendaires."""
    years = (level.index[-1] - level.index[0]).days / 365.25
    return (level.iloc[-1] / level.iloc[0]) ** (1 / years) - 1 if years > 0 else np.nan


def annualized_vol(level: pd.Series) -> float:
    return _rets(level).std() * np.sqrt(T)


def sharpe(level: pd.Series, rf: float = config.RISK_FREE_RATE) -> float:
    return (annualized_return(level) - rf) / annualized_vol(level)


def sortino(level: pd.Series, rf: float = config.RISK_FREE_RATE) -> float:
    """Comme le Sharpe, mais avec la seule volatilité des rendements négatifs."""
    r = _rets(level)
    downside = np.sqrt((np.minimum(r, 0) ** 2).mean()) * np.sqrt(T)
    return (annualized_return(level) - rf) / downside


def drawdown(level: pd.Series) -> pd.Series:
    return level / level.cummax() - 1


def max_drawdown(level: pd.Series) -> float:
    return drawdown(level).min()


def max_drawdown_duration(level: pd.Series) -> int:
    """Plus longue durée (en séances) passée sous un sommet précédent."""
    under = drawdown(level) < 0
    runs = under.groupby((~under).cumsum()).sum()
    return int(runs.max()) if len(runs) else 0


def calmar(level: pd.Series) -> float:
    mdd = max_drawdown(level)
    return annualized_return(level) / abs(mdd) if mdd < 0 else np.nan


def beta_alpha(level: pd.Series, bench: pd.Series, rf: float = config.RISK_FREE_RATE) -> tuple[float, float]:
    """Bêta et alpha de Jensen annualisé, par régression des rendements quotidiens excédentaires.

        r - rf = α + β (r_bench - rf) + ε
    """
    df = pd.concat([_rets(level), _rets(bench)], axis=1).dropna()
    rf_d = (1 + rf) ** (1 / T) - 1
    y, x = df.iloc[:, 0] - rf_d, df.iloc[:, 1] - rf_d
    beta = np.cov(y, x, ddof=1)[0, 1] / x.var()
    alpha_d = y.mean() - beta * x.mean()
    return beta, (1 + alpha_d) ** T - 1


def tracking_error(level: pd.Series, bench: pd.Series) -> float:
    df = pd.concat([_rets(level), _rets(bench)], axis=1).dropna()
    return (df.iloc[:, 0] - df.iloc[:, 1]).std() * np.sqrt(T)


def information_ratio(level: pd.Series, bench: pd.Series) -> float:
    excess = annualized_return(level) - annualized_return(bench.reindex(level.index).ffill())
    te = tracking_error(level, bench)
    return excess / te if te > 0 else np.nan


def var_cvar(level: pd.Series, q: float = 0.05) -> tuple[float, float]:
    """VaR et CVaR historiques quotidiennes (pertes en valeur négative)."""
    r = _rets(level)
    var = r.quantile(q)
    return var, r[r <= var].mean()


def capture_ratios(level: pd.Series, bench: pd.Series) -> tuple[float, float]:
    """Captures haussière et baissière, sur rendements mensuels.

    Haussière = rendement moyen de l'indice les mois où le benchmark monte / celui du
    benchmark ces mois-là ; idem à la baisse. Une stratégie défensive vise une capture
    baissière nettement inférieure à 1.
    """
    m = pd.concat([level, bench], axis=1).dropna().resample("ME").last().pct_change().dropna()
    up, down = m.iloc[:, 1] > 0, m.iloc[:, 1] < 0
    up_c = m.iloc[:, 0][up].mean() / m.iloc[:, 1][up].mean() if up.any() else np.nan
    down_c = m.iloc[:, 0][down].mean() / m.iloc[:, 1][down].mean() if down.any() else np.nan
    return up_c, down_c


def performance_report(level: pd.Series, bench: pd.Series | None = None,
                       rf: float = config.RISK_FREE_RATE) -> pd.Series:
    """Tous les indicateurs pour une série de niveaux, sur toute sa durée."""
    r = _rets(level)
    v, cv = var_cvar(level)
    out = {
        "Performance totale": total_return(level),
        "Performance annualisée": annualized_return(level),
        "Volatilité annualisée": annualized_vol(level),
        "Sharpe": sharpe(level, rf),
        "Sortino": sortino(level, rf),
        "Max drawdown": max_drawdown(level),
        "Durée max drawdown (séances)": max_drawdown_duration(level),
        "Calmar": calmar(level),
        "VaR 95 % quotidienne": v,
        "CVaR 95 % quotidienne": cv,
        "Skewness": r.skew(),
        "Kurtosis (excès)": r.kurt(),
    }
    if bench is not None:
        bench = bench.reindex(level.index).ffill()
        b, a = beta_alpha(level, bench, rf)
        up, down = capture_ratios(level, bench)
        out.update({
            "Bêta": b,
            "Alpha de Jensen annualisé": a,
            "Surperformance annualisée": annualized_return(level) - annualized_return(bench),
            "Tracking error": tracking_error(level, bench),
            "Ratio d'information": information_ratio(level, bench),
            "Capture haussière": up,
            "Capture baissière": down,
        })
    return pd.Series(out)


def report_by_period(levels: dict[str, pd.Series], bench: pd.Series | None = None,
                     periods: dict[str, tuple] | None = None,
                     rf: float = config.RISK_FREE_RATE) -> pd.DataFrame:
    """Rapport pour plusieurs indices et plusieurs périodes.

    periods : {"2019": ("2018-12-28", "2019-12-30"), ...}. Chaque période démarre au niveau
    de clôture de son premier jour, de sorte que les années s'enchaînent sans trou.
    Retourne un tableau (indicateur × (période, indice)).
    """
    if periods is None:
        periods = {"Total": (None, None)}
    cols = {}
    for pname, (a, b) in periods.items():
        for name, lvl in levels.items():
            l = lvl.loc[a:b]
            bb = bench.loc[a:b] if bench is not None else None
            cols[(pname, name)] = performance_report(l, bb, rf)
    return pd.DataFrame(cols)


def calendar_periods(rebal_dates: list[pd.Timestamp], end: pd.Timestamp) -> dict[str, tuple]:
    """Périodes annuelles entre deux rebalancements, plus la période totale."""
    bounds = list(rebal_dates) + [end]
    # Chaque période porte le nom de l'année suivie : 28/12/2018 -> 30/12/2019 = « 2019 ».
    p = {str(bounds[k + 1].year): (bounds[k], bounds[k + 1]) for k in range(len(bounds) - 1)}
    p["Total"] = (bounds[0], bounds[-1])
    return p
