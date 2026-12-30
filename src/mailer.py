"""Préparation du rapport risque/performance par e-mail. AUCUN ENVOI.

L'énoncé demande de préparer l'e-mail en Python via Outlook sans jamais l'envoyer : ce module
ne contient aucun appel d'envoi (vérifié par `tests/test_rendu.py`). L'utilisateur relit,
modifie le texte, ajoute les destinataires et clique lui-même sur Envoyer.

  1. `build_report`     : assemble objet, texte, tableaux, images et pièces jointes ;
  2. `save_files`       : écrit `rapport_indices.eml` (brouillon à ouvrir dans Outlook) et un
                          aperçu HTML, sur n'importe quel ordinateur ;
  3. `open_in_outlook`  : sous Windows avec Outlook classique, crée le message, l'enregistre
                          dans Brouillons et l'affiche.
"""
from __future__ import annotations

import base64
import html
import sys
from dataclasses import dataclass, field
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from . import config

REPORT_DIR = config.OUTPUT_DIR / "rapport_email"
KEY_COLS = ["Performance totale", "Performance annualisée", "Volatilité annualisée", "Sharpe",
            "Max drawdown", "Bêta", "Alpha de Jensen annualisé"]


@dataclass
class EmailReport:
    subject: str
    body: str                                       # HTML ; images appelées par cid:<nom>
    images: dict[str, bytes] = field(default_factory=dict)        # nom -> PNG, dans le corps
    attachments: dict[str, bytes] = field(default_factory=dict)   # nom de fichier -> contenu


# =========================================================================== contenu
def _fr(v, pct: bool = True, sign: bool = False) -> str:
    if pd.isna(v):
        return "—"
    s = f"{v:+.1%}" if pct and sign else f"{v:.1%}" if pct else f"{v:.2f}"
    return s.replace(".", ",").replace("%", " %")


def _table(df: pd.DataFrame, corner: str = "") -> str:
    """Tableau HTML en styles « en ligne » : Outlook ignore les feuilles de style."""
    cell = "padding:6px 10px;border-bottom:1px solid #e0e0e0;font-size:13px;"
    head = "".join(f'<th style="{cell}text-align:right;color:#444">{html.escape(str(c))}</th>' for c in df.columns)
    rows = "".join(
        f'<tr><td style="{cell}text-align:left"><b>{html.escape(str(i))}</b></td>'
        + "".join(f'<td style="{cell}text-align:right">{html.escape(str(v))}</td>' for v in r) + "</tr>"
        for i, r in zip(df.index, df.to_numpy()))
    return (f'<table cellspacing="0" cellpadding="0" style="border-collapse:collapse;margin:8px 0 18px">'
            f'<tr><th style="{cell}text-align:left;color:#444">{html.escape(corner)}</th>{head}</tr>{rows}</table>')


def build_report(table: pd.DataFrame, by_year: pd.DataFrame, figures: dict[str, go.Figure],
                 reference: str, start: pd.Timestamp, end: pd.Timestamp, comments: list[str],
                 inline: int = 2, currency: str = config.BASE_CURRENCY) -> EmailReport:
    """Assemble le message.

    table    : sortie de `report.comparison_table` (une ligne par indice ou marché).
    by_year  : performance par année (lignes = séries, colonnes = années).
    figures  : titre -> figure Plotly. Les `inline` premières apparaissent dans le corps du
               message ; toutes sont jointes, en PNG et dans un seul fichier HTML interactif.
    comments : phrases de commentaire, à relire et à modifier avant l'envoi.
    """
    period = f"{start:%d/%m/%Y} au {end:%d/%m/%Y}"
    t = table.reindex(columns=KEY_COLS)
    shown = pd.DataFrame({c: [_fr(v, pct=c not in ("Sharpe", "Bêta"),
                                  sign=c.startswith(("Performance", "Alpha"))) for v in t[c]]
                          for c in t.columns}, index=t.index)
    shown.columns = ["Performance totale", "Par an", "Volatilité", "Sharpe", "Perte maximale", "Bêta", "Alpha par an"]
    years = by_year.map(lambda v: _fr(v, sign=True))

    images, attachments, blocks = {}, {}, []
    parts = []
    for i, (title, fig) in enumerate(figures.items()):
        name = f"graphique_{i + 1}"
        png = fig.to_image(format="png", width=1000, height=fig.layout.height or 480, scale=1.5)
        attachments[f"{name}.png"] = png
        if i < inline:
            images[name] = png
            blocks.append(f'<p style="margin:14px 0 4px"><b>{html.escape(title)}</b></p>'
                          f'<img src="cid:{name}" width="760" alt="{html.escape(title)}">')
        parts.append(f"<h2>{html.escape(title)}</h2>" + fig.to_html(full_html=False, include_plotlyjs=False))
    attachments["graphiques_interactifs.html"] = (
        '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Graphiques interactifs</title>'
        f'{_plotly_script()}</head><body style="font-family:Arial,sans-serif;max-width:1100px;margin:auto">'
        f"<h1>Indices de style, {period}</h1>" + "".join(parts) + "</body></html>").encode("utf-8")

    body = (
        '<html><body style="font-family:Calibri,Arial,sans-serif;font-size:15px;color:#191919">'
        "<p>Bonjour,</p>"
        f"<p>Voici le rapport de risque et de performance de nos trois indices de style (univers S&amp;P 500 et "
        f"Stoxx 600), du {period}, en {currency}.</p>"
        "<ul>" + "".join(f"<li>{html.escape(c)}</li>" for c in comments) + "</ul>"
        f'<p style="margin-bottom:2px"><b>Risque et performance</b></p>{_table(shown)}'
        f'<p style="margin-bottom:2px"><b>Performance par année suivie</b></p>{_table(years)}'
        + "".join(blocks) +
        '<p style="font-size:12px;color:#555;margin-top:18px">Indices de prix, sans dividendes ni frais. Taux sans '
        f"risque : {_fr(config.RISK_FREE_RATE)}. Bêta et alpha mesurés contre : {html.escape(reference)}. Univers : "
        "composition d'octobre 2022, d'où un biais du survivant qui flatte les niveaux. Les graphiques interactifs "
        "sont en pièce jointe (connexion Internet nécessaire pour les afficher).</p>"
        "<p>Bien cordialement,</p></body></html>")
    return EmailReport(f"Rapport risque et performance de nos trois indices, {period}", body, images, attachments)


def _plotly_script() -> str:
    """Balise qui charge Plotly depuis son CDN (évite 5 Mo de JavaScript par pièce jointe)."""
    page = go.Figure().to_html(full_html=False, include_plotlyjs="cdn")
    a = page.index("<script", page.index("cdn.plot.ly") - 200 if page.index("cdn.plot.ly") > 200 else 0)
    return page[a:page.index("</script>", page.index("cdn.plot.ly")) + len("</script>")]


# =========================================================================== brouillons
def to_message(rep: EmailReport) -> EmailMessage:
    """Message standard. `X-Unsent: 1` : Outlook classique l'ouvre en rédaction, pas en lecture."""
    msg = EmailMessage()
    msg["Subject"] = rep.subject
    msg["X-Unsent"] = "1"
    msg.set_content("Ce rapport est au format HTML : ouvrez-le dans un logiciel de messagerie qui l'affiche.")
    msg.add_alternative(rep.body, subtype="html")
    for name, png in rep.images.items():
        msg.get_payload()[1].add_related(png, "image", "png", cid=f"<{name}>", filename=f"{name}.png",
                                         disposition="inline")
    for fname, data in rep.attachments.items():
        kind = ("image", "png") if fname.endswith(".png") else ("text", "html")
        msg.add_attachment(data, maintype=kind[0], subtype=kind[1], filename=fname)
    return msg


def save_files(rep: EmailReport, out_dir: Path | str = REPORT_DIR) -> dict[str, Path]:
    """Écrit le brouillon .eml, l'aperçu à ouvrir dans un navigateur et les pièces jointes."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {"eml": out / "rapport_indices.eml", "aperçu": out / "apercu_email.html"}
    paths["eml"].write_bytes(to_message(rep).as_bytes())
    page = rep.body
    for name, png in rep.images.items():
        page = page.replace(f"cid:{name}", "data:image/png;base64," + base64.b64encode(png).decode())
    paths["aperçu"].write_text(page.replace("<html>", '<html><head><meta charset="utf-8"></head>', 1), encoding="utf-8")
    for fname, data in rep.attachments.items():
        (out / fname).write_bytes(data)
        paths[fname] = out / fname
    return paths


def open_in_outlook(rep: EmailReport, out_dir: Path | str = REPORT_DIR):
    """Crée le brouillon dans Outlook classique (Windows) et l'affiche. Ne l'envoie pas.

    Demande `pip install pywin32`. Le nouvel Outlook et Outlook pour Mac n'acceptent pas ce
    pilotage : utiliser alors le fichier .eml ou copier l'aperçu dans un nouveau message.
    """
    if sys.platform != "win32":
        raise RuntimeError("Outlook ne se pilote que sous Windows : ouvrez plutôt rapport_indices.eml.")
    import win32com.client
    return _fill_outlook_item(win32com.client.Dispatch("Outlook.Application"), rep, save_files(rep, out_dir))


def _fill_outlook_item(app, rep: EmailReport, paths: dict[str, Path]):
    CID = "http://schemas.microsoft.com/mapi/proptag/0x3712001F"      # identifiant d'une image du corps
    mail = app.CreateItem(0)
    mail.Subject = rep.subject
    for name in rep.images:
        att = mail.Attachments.Add(str(Path(paths[f"{name}.png"]).resolve()))
        att.PropertyAccessor.SetProperty(CID, name)
    for fname in rep.attachments:
        if fname.removesuffix(".png") not in rep.images:              # déjà dans le corps
            mail.Attachments.Add(str(Path(paths[fname]).resolve()))
    mail.HTMLBody = rep.body
    mail.Save()                                                        # dossier Brouillons
    mail.Display()                                                     # l'utilisateur relit et décide
    return mail
