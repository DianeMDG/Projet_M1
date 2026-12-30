"""Contrôles rapides du suivi, du test au hasard et de l'e-mail. Lancer : python -m pytest tests -q"""
import ast
import email
import sys
from email import policy
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src import config, indices, mailer, monitoring, report
from src.data_loader import load_market_data


@pytest.fixture(scope="module")
def md():
    return load_market_data()


@pytest.mark.parametrize("name", indices.ALL)
def test_suivi(md, name):
    """Avec rebalancement : l'indice du rendu. Sans : même première année, un seul panier."""
    spec = indices.ALL[name]
    ref = report.run_index(md, spec)
    a = monitoring.monitor_index(md, spec, "2018-12-31", "2021-12-31")
    b = monitoring.monitor_index(md, spec, "2018-12-31", "2021-12-31", rebalance=False)
    assert np.allclose(a.level, ref.level)
    assert len(b.rebalances) == 1
    first = slice(None, config.REBAL_DATES[1])
    assert np.allclose(a.level.loc[first], b.level.loc[first])


@pytest.mark.parametrize("name", indices.ALL)
def test_hasard_meme_regle(md, name, monkeypatch):
    """Si les scores ne sont pas mélangés, un « tirage » doit redonner l'indice (sans tampon)."""
    class NoShuffle:
        def permutation(self, x):
            return x
    monkeypatch.setattr(monitoring.np.random, "default_rng", lambda seed: NoShuffle())
    res = report.run_index(md, indices.ALL[name].with_(buffer=None))
    t = monitoring.random_selection_test(md, res, n_sims=2)
    assert np.allclose(t["sims"].iloc[0], t["index"], atol=1e-9)


@pytest.fixture(scope="module")
def rep():
    tab = pd.DataFrame(0.1, index=["Momentum", "Marché"], columns=mailer.KEY_COLS)
    figs = {t: go.Figure(go.Scatter(x=[1, 2], y=[1, 2])) for t in ("A", "B", "C")}
    return mailer.build_report(tab, pd.DataFrame({"2019": [0.1]}, index=["Momentum"]), figs, "Marché",
                               pd.Timestamp("2018-12-28"), pd.Timestamp("2021-12-30"), ["Commentaire."])


def test_email_brouillon(rep):
    msg = email.message_from_bytes(mailer.to_message(rep).as_bytes(), policy=policy.default)
    assert msg["X-Unsent"] == "1" and msg["To"] is None
    names = [a.get_filename() for a in msg.iter_attachments()]
    assert "graphiques_interactifs.html" in names and "graphique_3.png" in names
    cids = {p["Content-ID"] for p in msg.walk() if p["Content-ID"]}
    assert cids == {"<graphique_1>", "<graphique_2>"}


def test_aucun_envoi():
    """Aucun appel d'envoi dans tout le code du projet."""
    for f in (ROOT / "src").glob("*.py"):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute):
                assert node.attr.lower() not in ("send", "sendmail", "send_message"), f"{f.name}:{node.lineno}"
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mods = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                assert "smtplib" not in mods, f.name


def test_outlook_simule(rep, tmp_path):
    """Faux Outlook : le message est enregistré et affiché ; tout autre appel ferait échouer le test."""
    calls = []

    class Att:
        class PropertyAccessor:
            SetProperty = staticmethod(lambda k, v: calls.append(("cid", v)))

    class Mail:
        class Attachments:
            Add = staticmethod(lambda p: calls.append(("pj", Path(p).name)) or Att())
        def Save(self): calls.append("Save")
        def Display(self): calls.append("Display")

    class App:
        CreateItem = staticmethod(lambda kind: Mail())

    mailer._fill_outlook_item(App(), rep, mailer.save_files(rep, tmp_path))
    assert calls[-2:] == ["Save", "Display"]
    assert ("cid", "graphique_1") in calls and ("pj", "graphiques_interactifs.html") in calls
