"""Graphiques Plotly du projet.

Conventions communes à toutes les figures :
  * couleurs catégorielles dans un ordre fixe (un indice garde toujours la même couleur) ;
  * benchmarks en gris, en pointillés, pour que les indices restent au premier plan ;
  * un seul axe vertical par graphique ;
  * survol activé (valeur exacte au passage de la souris) ;
  * chaque figure s'exporte en HTML interactif et en PNG (`save_figure`).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from . import config
from .metrics import drawdown

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
BENCH = ["#4a4a4a", "#9a9a9a", "#6b6b6b", "#bdbdbd"]
BENCH_DASH = ["dash", "dot", "dashdot", "longdash"]
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"
SEQ_BLUE = ["#eaf2fc", "#b9d4f6", "#7fb0ec", "#4a8fe3", "#257de0", "#1a5aa6", "#103b6e"]


def setup_notebook(interactive: bool = False) -> None:
    """Choisit l'affichage des figures Plotly dans les notebooks.

    interactive=False (défaut) : image PNG. C'est le seul format que GitHub affiche : son
        aperçu des notebooks n'exécute pas le JavaScript de Plotly, et une sortie
        interactive y apparaît vide.
    interactive=True : figures interactives (survol, zoom) dans Jupyter ou VS Code.
    Dans les deux cas, `save_figure` écrit aussi une version HTML interactive.
    """
    import plotly.io as pio
    pio.renderers["png"].width = 1000
    pio.renderers.default = "notebook_connected" if interactive else "png"


def _layout(fig: go.Figure, title: str, ytitle: str = "", yfmt: str | None = None,
            height: int = 480) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, x=0.01, xanchor="left", font=dict(size=17, color=TEXT)),
        template="plotly_white", height=height, margin=dict(l=70, r=30, t=60, b=100),
        font=dict(family="Inter, Helvetica, Arial, sans-serif", size=12, color=TEXT_2),
        legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="left", x=0,
                    font=dict(color=TEXT)),
        hovermode="x unified", plot_bgcolor="white",
    )
    fig.update_xaxes(showgrid=False, linecolor=GRID, ticks="outside", tickcolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zeroline=False, title_text=ytitle,
                     tickformat=yfmt if yfmt else None)
    return fig


def _rebal_lines(fig: go.Figure, dates) -> None:
    for d in dates[1:]:
        fig.add_vline(x=pd.Timestamp(d), line=dict(color="#bdbdbd", width=1, dash="dot"))


def save_figure(fig: go.Figure, name: str, out_dir: Path | str = config.OUTPUT_DIR,
                png: bool = True) -> dict:
    """Écrit la figure en HTML (interactif) et, si possible, en PNG (pour l'e-mail)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"html": out_dir / f"{name}.html"}
    fig.write_html(paths["html"], include_plotlyjs="cdn")
    if png:
        try:
            paths["png"] = out_dir / f"{name}.png"
            fig.write_image(paths["png"], scale=2)
        except Exception as exc:  # kaleido absent ou sans navigateur : le HTML suffit
            paths.pop("png")
            print(f"PNG non écrit pour {name} : {exc}")
    return paths


# =========================================================================== performance
def plot_performance(levels: dict[str, pd.Series], benchmarks: dict[str, pd.Series] | None = None,
                     rebal_dates=None, title: str = "Indices et benchmarks, base 100",
                     currency: str = config.BASE_CURRENCY) -> go.Figure:
    """Indices et benchmarks rebasés à 100 au premier jour, rebalancements en pointillés."""
    fig = go.Figure()
    for i, (name, s) in enumerate(levels.items()):
        s = 100 * s / s.iloc[0]
        fig.add_trace(go.Scatter(x=s.index, y=s, name=name, mode="lines",
                                 line=dict(color=SERIES[i % 8], width=2),
                                 hovertemplate="%{y:.1f}"))
    for j, (name, s) in enumerate((benchmarks or {}).items()):
        s = 100 * s / s.iloc[0]
        fig.add_trace(go.Scatter(x=s.index, y=s, name=name, mode="lines",
                                 line=dict(color=BENCH[j % 4], width=1.6, dash=BENCH_DASH[j % 4]),
                                 hovertemplate="%{y:.1f}"))
    if rebal_dates is not None:
        _rebal_lines(fig, rebal_dates)
    return _layout(fig, title, f"Niveau (base 100, {currency})")


def plot_drawdown(levels: dict[str, pd.Series], benchmarks: dict[str, pd.Series] | None = None,
                  title: str = "Drawdowns : baisse depuis le dernier sommet") -> go.Figure:
    fig = go.Figure()
    for i, (name, s) in enumerate(levels.items()):
        fig.add_trace(go.Scatter(x=s.index, y=drawdown(s), name=name, mode="lines",
                                 line=dict(color=SERIES[i % 8], width=2), hovertemplate="%{y:.1%}"))
    for j, (name, s) in enumerate((benchmarks or {}).items()):
        fig.add_trace(go.Scatter(x=s.index, y=drawdown(s), name=name, mode="lines",
                                 line=dict(color=BENCH[j % 4], width=1.6, dash=BENCH_DASH[j % 4]),
                                 hovertemplate="%{y:.1%}"))
    return _layout(fig, title, "Drawdown", ".0%")


def plot_rolling_risk(levels: dict[str, pd.Series], bench: pd.Series | None = None,
                      window: int = 63, what: str = "vol") -> go.Figure:
    """Volatilité annualisée glissante (`what="vol"`) ou bêta glissant (`what="beta"`)."""
    fig = go.Figure()
    for i, (name, s) in enumerate(levels.items()):
        r = s.pct_change()
        if what == "vol":
            y = r.rolling(window).std() * np.sqrt(config.TRADING_DAYS)
        else:
            rb = bench.reindex(s.index).ffill().pct_change()
            y = r.rolling(window).cov(rb) / rb.rolling(window).var()
        fig.add_trace(go.Scatter(x=y.index, y=y, name=name, mode="lines",
                                 line=dict(color=SERIES[i % 8], width=2),
                                 hovertemplate="%{y:.2f}" if what == "beta" else "%{y:.1%}"))
    label = "Volatilité annualisée" if what == "vol" else "Bêta"
    return _layout(fig, f"{label} glissante sur {window} séances", label,
                   ".0%" if what == "vol" else None)


# =========================================================================== composition
def _fold_categories(df: pd.DataFrame, keep: int = 7) -> pd.DataFrame:
    """Garde les `keep` catégories les plus lourdes et regroupe le reste en « Autres »."""
    order = df.mean(axis=1).sort_values(ascending=False).index
    if len(order) <= keep + 1:
        return df.loc[order]
    out = df.loc[order[:keep]]
    out.loc["Autres"] = df.loc[order[keep:]].sum()
    return out


def plot_allocation(alloc: pd.DataFrame, bench_alloc: pd.Series | None = None,
                    title: str = "Répartition sectorielle à chaque rebalancement") -> go.Figure:
    """Barres empilées à 100 % : une barre par rebalancement, plus le benchmark si fourni.

    `alloc` vient de `IndexResult.allocation(md, by="bics1" | "country" | "region")`.
    """
    df = alloc.copy()
    df.columns = [c.strftime("%d/%m/%Y") if hasattr(c, "strftime") else str(c) for c in df.columns]
    if bench_alloc is not None:
        df["Univers"] = bench_alloc.reindex(df.index.union(bench_alloc.index)).fillna(0)
        df = df.fillna(0)
    df = _fold_categories(df)
    fig = go.Figure()
    for i, cat in enumerate(df.index):
        color = "#bdbdbd" if cat == "Autres" else SERIES[i % 8]
        fig.add_trace(go.Bar(x=list(df.columns), y=df.loc[cat], name=str(cat),
                             marker=dict(color=color, line=dict(color="white", width=2)),
                             hovertemplate=f"{cat} : %{{y:.1%}}<extra></extra>"))
    fig.update_layout(barmode="stack", bargap=0.35)
    fig = _layout(fig, title, "Poids", ".0%")
    fig.update_layout(hovermode="closest")
    return fig


def plot_top_holdings(weights: pd.Series, names: pd.Series | None = None, k: int = 10,
                      title: str = "Dix premières positions") -> go.Figure:
    w = weights.sort_values(ascending=False).head(k)[::-1]
    labels = [f"{names.get(t, t)} ({t})" if names is not None else t for t in w.index]
    fig = go.Figure(go.Bar(x=w.values, y=labels, orientation="h",
                           marker=dict(color=SERIES[0]), hovertemplate="%{x:.2%}<extra></extra>"))
    fig = _layout(fig, title, "", None, height=420)
    fig.update_xaxes(tickformat=".1%", showgrid=True, gridcolor=GRID)
    fig.update_yaxes(showgrid=False)
    fig.update_layout(hovermode="closest", showlegend=False)
    return fig


def entries_exits_table(result, names: pd.Series | None = None) -> pd.DataFrame:
    """Tableau des entrées et sorties, nom de la société en clair (hors construction initiale)."""
    ee = result.entries_exits()
    first = result.rebalances[0].date
    ee = ee[ee["date"] != first].copy()
    if names is not None:
        ee["société"] = ee["ticker"].map(names)
    return ee


def plot_entries_exits(result) -> go.Figure:
    """Nombre d'entrées et de sorties à chaque rebalancement, et rotation."""
    ee = result.entries_exits()
    ee = ee[ee["date"] != result.rebalances[0].date]
    counts = ee.groupby(["date", "mouvement"]).size().unstack(fill_value=0)
    x = [d.strftime("%d/%m/%Y") for d in counts.index]
    fig = go.Figure()
    for i, mv in enumerate(["entrée", "sortie"]):
        if mv in counts:
            fig.add_trace(go.Bar(x=x, y=counts[mv], name=mv.capitalize() + "s",
                                 marker=dict(color=SERIES[i]),
                                 hovertemplate="%{y} titres<extra></extra>"))
    to = result.turnover().iloc[1:]
    title = "Entrées et sorties à chaque rebalancement — rotation " + \
            ", ".join(f"{d.year} : {v:.0%}" for d, v in to.items())
    fig.update_layout(barmode="group", bargap=0.4)
    fig = _layout(fig, title, "Nombre de titres", height=400)
    fig.update_layout(hovermode="closest")
    return fig


# =========================================================================== devise
def plot_currency_effect(unhedged: pd.Series, hedged: pd.Series, currency: str,
                         title: str | None = None) -> go.Figure:
    """Même indice avec et sans effet de change ; l'écart est la contribution du change."""
    a, b = 100 * unhedged / unhedged.iloc[0], 100 * hedged / hedged.iloc[0]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=a.index, y=a, name=f"En {currency}, change subi",
                             line=dict(color=SERIES[0], width=2), hovertemplate="%{y:.1f}"))
    fig.add_trace(go.Scatter(x=b.index, y=b, name="Change neutralisé (couvert)",
                             line=dict(color=SERIES[1], width=2), hovertemplate="%{y:.1f}"))
    fx_part = a.iloc[-1] / b.iloc[-1] - 1
    t = title or f"Effet du change : {fx_part:+.1%} sur la période"
    return _layout(fig, t, f"Niveau (base 100, {currency})")


# =========================================================================== calibration
def plot_calibration_heatmap(grid: pd.DataFrame, x: str, y: str, value: str,
                             fixed: dict | None = None, title: str | None = None,
                             fmt: str = ".2f") -> go.Figure:
    """Carte de chaleur d'une mesure de calibration selon deux paramètres.

    `fixed` fige les autres paramètres de la grille (par exemple la pondération).
    Une zone stable, plutôt qu'un point isolé, signale une règle robuste.
    """
    g = grid.copy()
    for k, v in (fixed or {}).items():
        g = g[g[k] == v]
    piv = g.pivot_table(index=y, columns=x, values=value, aggfunc="mean")
    # Ordre des paramètres tel que dans la grille (et non alphabétique).
    piv = piv.reindex(index=[v for v in pd.unique(g[y]) if v in piv.index],
                      columns=[v for v in pd.unique(g[x]) if v in piv.columns])
    text = [[format(v, fmt) for v in row] for row in piv.values]
    fig = go.Figure(go.Heatmap(z=piv.values, x=[str(c) for c in piv.columns],
                               y=[str(i) for i in piv.index], text=text, texttemplate="%{text}",
                               colorscale=[[i / (len(SEQ_BLUE) - 1), c] for i, c in enumerate(SEQ_BLUE)],
                               hovertemplate=f"{x} = %{{x}}<br>{y} = %{{y}}<br>{value} = %{{text}}<extra></extra>",
                               xgap=2, ygap=2, colorbar=dict(title="")))
    fig = _layout(fig, title or value, y, height=380)
    fig.update_xaxes(title_text=x, type="category")
    fig.update_yaxes(type="category", showgrid=False)
    fig.update_layout(hovermode="closest")
    return fig


# =========================================================================== tableau
def format_report(report: pd.DataFrame) -> pd.DataFrame:
    """Met en forme un rapport de `metrics.report_by_period` pour l'affichage (texte)."""
    pct_rows = {"Performance totale", "Performance annualisée", "Volatilité annualisée",
                "Max drawdown", "VaR 95 % quotidienne", "CVaR 95 % quotidienne",
                "Alpha de Jensen annualisé", "Surperformance annualisée", "Tracking error"}
    out = report.copy().astype(object)
    for idx in report.index:
        for col in report.columns:
            v = report.loc[idx, col]
            if pd.isna(v):
                out.loc[idx, col] = "—"
            elif idx in pct_rows:
                out.loc[idx, col] = f"{v:.1%}"
            elif "séances" in idx:
                out.loc[idx, col] = f"{int(v)}"
            else:
                out.loc[idx, col] = f"{v:.2f}"
    return out


# =========================================================================== hasard
def plot_random_test(test: dict, metric: str = "Performance totale") -> go.Figure:
    """Distribution des paniers tirés au hasard (gris) et position de l'indice (trait)."""
    s, own = test["sims"][metric], test["index"][metric]
    beaten = test["summary"].loc[metric, "tirages battus"]
    fmt = {"Sharpe": ".2f", "Volatilité": ".1%"}.get(metric, ".0%")
    fig = go.Figure(go.Histogram(x=s, nbinsx=60, marker=dict(color="#bdbdbd"), name="Tirages au hasard",
                                 hovertemplate="%{x}<br>%{y} tirages<extra></extra>"))
    fig.add_vline(x=own, line=dict(color=SERIES[0], width=3),
                  annotation=dict(text=f"{test['name']} : {format(own, fmt)}", font=dict(color=SERIES[0], size=13)))
    n = f"{test['n_sims']:,}".replace(",", " ")
    word = {"Performance totale": "performance supérieure à", "Volatilité": "volatilité plus basse que",
            "Sharpe": "Sharpe supérieur à", "Max drawdown": "perte maximale moins forte que"}[metric]
    share = f"{beaten:.1%}".replace(".", ",").replace("%", " %")
    fig = _layout(fig, f"{test['name']} : {word} {share} des {n} paniers au hasard", "Nombre de tirages", height=380)
    fig.update_xaxes(tickformat=fmt, title_text=metric)
    fig.update_layout(hovermode="closest", showlegend=False)
    return fig
