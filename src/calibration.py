"""Calibration des facteurs de prix sur 2011-2018.

Méthode (voir le notebook de chaque indice) :
  * rebalancements de fin 2011 à fin 2017, suivi jusqu'au 28/12/2018 ;
  * apprentissage = suivi 2012-2015, validation = suivi 2016-2018 ;
  * grille courte annoncée à l'avance (9 à 18 combinaisons) ;
  * on retient une combinaison au cœur d'une zone stable, pas le meilleur point isolé.

Les paramètres de la grille peuvent être des champs de `IndexSpec` (pct, weighting...)
ou des paramètres de la fonction de score, préfixés par « factor. » (factor.window...).
"""
from __future__ import annotations

import itertools

import pandas as pd

from . import config
from .index_engine import IndexSpec, ThematicIndex, equal_weight_benchmark
from .metrics import annualized_return, annualized_vol, beta_alpha, max_drawdown, sharpe, tracking_error


def calibration_rebal_dates() -> list[pd.Timestamp]:
    return config.CALIB_TRAIN_REBAL + config.CALIB_VALID_REBAL


def _apply(spec: IndexSpec, params: dict) -> IndexSpec:
    fp = dict(spec.factor_params)
    direct = {}
    for k, v in params.items():
        if k.startswith("factor."):
            fp[k.split(".", 1)[1]] = v
        else:
            direct[k] = v
    return spec.with_(factor_params=fp, **direct)


def _stats(level: pd.Series, bench: pd.Series, prefix: str) -> dict:
    b = bench.reindex(level.index).ffill()
    excess = annualized_return(level) - annualized_return(b)
    te = tracking_error(level, b)
    return {
        f"{prefix} perf. annualisée": annualized_return(level),
        f"{prefix} volatilité": annualized_vol(level),
        f"{prefix} Sharpe": sharpe(level),
        f"{prefix} max drawdown": max_drawdown(level),
        f"{prefix} surperf. vs EW": excess,
        f"{prefix} ratio d'information vs EW": excess / te if te > 0 else float("nan"),
        f"{prefix} bêta vs EW": beta_alpha(level, b)[0],
    }


def run_grid(md, base_spec: IndexSpec, grid: dict[str, list],
             currency: str = config.BASE_CURRENCY) -> pd.DataFrame:
    """Lance l'indice pour chaque combinaison de la grille et mesure apprentissage et validation.

    Le benchmark de comparaison est l'univers de départ équipondéré (mêmes filtres) : il isole
    l'apport du style. Retourne une ligne par combinaison.
    """
    dates = calibration_rebal_dates()
    end = config.CALIB_END
    split = md.trading_day(config.CALIB_VALID_REBAL[0])
    ew = equal_weight_benchmark(md, base_spec, dates, end, currency).level

    rows = []
    keys = list(grid)
    for values in itertools.product(*(grid[k] for k in keys)):
        params = dict(zip(keys, values))
        res = ThematicIndex(_apply(base_spec, params)).run(md, dates, end, currency)
        lvl = res.level
        row = dict(params)
        row.update(_stats(lvl.loc[:split], ew.loc[:split], "Apprentissage"))
        row.update(_stats(lvl.loc[split:], ew.loc[split:], "Validation"))
        row.update(_stats(lvl, ew, "2012-2018"))
        row["Rotation moyenne"] = res.turnover().iloc[1:].mean()
        row["Nb titres moyen"] = sum(len(rb.weights) for rb in res.rebalances) / len(res.rebalances)
        rows.append(row)

    # Ligne de référence : l'univers équipondéré lui-même (surperformance nulle par construction).
    ref = {k: "univers EW" for k in keys}
    for prefix, sl in [("Apprentissage", slice(None, split)), ("Validation", slice(split, None)),
                       ("2012-2018", slice(None, None))]:
        ref.update(_stats(ew.loc[sl], ew.loc[sl], prefix))
    ref["Rotation moyenne"], ref["Nb titres moyen"] = float("nan"), float("nan")
    rows.append(ref)
    return pd.DataFrame(rows)
