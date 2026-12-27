"""Analyse complète d'un indice : construction, benchmarks, rapport risque/performance.

Ces fonctions évitent de réécrire la même analyse dans chaque notebook : les notebooks
01, 02, 03 et le notebook de rendu les appellent avec la définition de l'indice.
"""
from __future__ import annotations

import pandas as pd

from . import config
from .data_loader import MarketData
from .index_engine import IndexResult, IndexSpec, ThematicIndex, equal_weight_benchmark, parent_benchmark
from .metrics import calendar_periods, performance_report, report_by_period

PARENT_NAMES = {"global": "Composite S&P 500 + Stoxx 600", "us": "S&P 500", "europe": "Stoxx 600"}


def rebase(s: pd.Series, start: pd.Timestamp | None = None, base: float = 100.0) -> pd.Series:
    s = s.loc[start:] if start is not None else s
    return base * s / s.iloc[0]


def run_index(md: MarketData, spec: IndexSpec, currency: str = config.BASE_CURRENCY,
              rebal_dates=config.REBAL_DATES, end=config.TRACK_END, hedged: bool = False) -> IndexResult:
    return ThematicIndex(spec).run(md, rebal_dates, end, currency, hedged)


def benchmark_set(md: MarketData, spec: IndexSpec, currency: str = config.BASE_CURRENCY,
                  rebal_dates=config.REBAL_DATES, end=config.TRACK_END) -> dict[str, pd.Series]:
    """Benchmarks d'un indice, tous dans `currency`, base 100 au premier rebalancement.

    * indice parent capitalisé (S&P 500, Stoxx 600, ou leur composite pour un univers global) ;
    * pour un univers global, les deux indices séparément ;
    * l'univers de départ équipondéré, mêmes filtres (porte le même biais du survivant).
    """
    start = md.trading_day(rebal_dates[0])
    out = {PARENT_NAMES[spec.region]: parent_benchmark(md, spec.region, rebal_dates, end, currency)}
    if spec.region == "global":
        for name in ("SPX", "SXXP"):
            s = md.benchmark_in(name, currency).loc[start:md.trading_day(end)]
            out["S&P 500" if name == "SPX" else "Stoxx 600"] = rebase(s)
    out["Univers équipondéré"] = equal_weight_benchmark(md, spec, rebal_dates, end, currency).level
    return out


def full_report(levels: dict[str, pd.Series], bench: pd.Series,
                rebal_dates=config.REBAL_DATES, end=config.TRACK_END) -> pd.DataFrame:
    """Tous les indicateurs, par année suivie et sur la période, contre `bench`."""
    return report_by_period(levels, bench, calendar_periods(rebal_dates, end))


KEY_ROWS = ["Performance totale", "Performance annualisée", "Volatilité annualisée", "Sharpe",
            "Max drawdown", "Bêta", "Alpha de Jensen annualisé", "Surperformance annualisée",
            "Tracking error", "Ratio d'information"]


def comparison_table(indices: dict[str, pd.Series], benches: dict[str, pd.Series],
                     reference: str, start=None, end=None) -> pd.DataFrame:
    """Une ligne par indice et benchmark : indicateurs clés contre `reference`, sur [start, end]."""
    ref = benches[reference].loc[start:end]
    rows = {}
    for name, lvl in {**indices, **benches}.items():
        l = lvl.loc[start:end]
        rows[name] = performance_report(l, ref if name != reference else None)
    return pd.DataFrame(rows).T.reindex(columns=KEY_ROWS)


def excess_by_year(indices: dict[str, pd.Series], bench: pd.Series,
                   rebal_dates=config.REBAL_DATES, end=config.TRACK_END) -> pd.DataFrame:
    """Écart de performance de chaque indice au benchmark, année par année."""
    out = {}
    for pname, (a, b) in calendar_periods(rebal_dates, end).items():
        rb = bench.loc[a:b]
        out[pname] = {n: (l.loc[a:b].iloc[-1] / l.loc[a:b].iloc[0]) - (rb.iloc[-1] / rb.iloc[0])
                      for n, l in indices.items()}
    return pd.DataFrame(out)


def universe_allocation(md: MarketData, result: IndexResult, by: str = "bics1", i: int = 0) -> pd.Series:
    """Répartition de l'univers éligible au rebalancement `i`, pondéré par la capitalisation.

    Sert de point de comparaison aux graphiques de répartition : l'écart entre l'indice et
    l'univers montre les paris sectoriels ou géographiques que porte le style.
    """
    from .universe import static_country
    from .weighting import market_cap_eur
    rb = result.rebalances[i]
    mc, _ = market_cap_eur(md, rb.date, rb.scores.index)
    labels = static_country(md) if by == "country" else md.members[by]
    return (mc.groupby(labels.reindex(mc.index)).sum() / mc.sum()).rename("Univers (capitalisé)")


def rebalance_summary(result: IndexResult) -> pd.DataFrame:
    """Taille de l'univers, nombre de titres, rotation et premier poids à chaque rebalancement."""
    to = result.turnover()
    return pd.DataFrame([{
        "date": rb.date.date(), "univers éligible": rb.universe_size, "titres retenus": len(rb.weights),
        "poids max": rb.weights.max(), "nombre effectif de titres": 1 / (rb.weights ** 2).sum(),
        "rotation": to[rb.date],
    } for rb in result.rebalances]).set_index("date")
