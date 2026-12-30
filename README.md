# Projet_M1

## 📌 Règle de travail (merci Gemini)

Pour éviter les doublons et que personne ne soit perdu, **merci de mettre à jour ce fichier à chaque fois que vous modifiez le projet** (enfin comme vous le sentez, c'est juste histoire de ne pas se perdre quoi).

Avant de commencer :
1. Regardez le journal ci-dessous pour voir ce qui a déjà été fait et ce qu'il reste à faire.
2. Si vous ajoutez ou modifiez un fichier, notez-le ici **immédiatement après votre push**. (chacun doit push au moins une grosse partie pcq le prof peut voir qui a push quoi, donc grosso modo on essaie de se démerder pour avoir chahcun à peu près le même nombre de branches pour ne pas qu'il se doute du traquenard)

---

## 📝 Journal des modifications (la forme est moche donc faites comme vous le sentez)

| Date | Qui | Ce qui a été fait | À faire / À ne pas toucher |
| :--- | :--- | :--- | :--- |
| 27/12 | Diane | Création du dépôt GitHub et du README | Ajouter le code Python de base |
| 27/12 | Aaron | Structure du projet, modules `src/` (données, univers, facteurs, pondération, moteur, métriques, graphiques, calibration), données nettoyées, notebooks 00 (nettoyage), 01 et 02 (calibration Momentum et Low Vol), `references.md` | Choisir les paramètres Momentum et Low Vol, puis écrire la partie 2 des notebooks 01 et 02 |
| 27/12 | Aaron | Paramètres retenus (`src/indices.py`), partie 2 des notebooks 01 et 02 (suivi 2019-2021, rapports, bonus 2022), notebook 03 (Value), notebook de rendu provisoire `rendu/projet_indices.ipynb` avec comparaison aux benchmarks, rapports et conclusion | E-mail Outlook ; relecture du notebook de rendu ; préparation de l'oral |
| 27/12 | Aaron | Calendrier commun : seulement les jours où les deux marchés sont ouverts, 1 an = 246 séances. Calibration, suivi et textes mis à jour | Ne pas revenir à l'union des calendriers (rendements nuls les jours fériés) |
| 27/12 | Aaron | Correction des P/B, PER et capitalisations 2020 de l'Excel, calculés avec un prix de novembre 2022 (`src/data_loader.py`, `data/external/ajustements_titres.csv`, notebook 00). Tous les notebooks relancés, textes mis à jour ; biais du survivant ramené de 3 à 1,4 point par an. Value : +34,8 % sur 2019-2021 (+34,9 % avant), avec environ un tiers de titres différents | Vérifier les facteurs marqués « non établi » ; ne pas utiliser les P/B et PER bruts de l'Excel |
| 30/12 | Aaron | Section sur les divisions d'actions (stock splits) dans le notebook de rendu et liste complète dans le notebook 00 : 62 divisions, facteurs dans `data/external/ajustements_titres.csv` | Ajouter au CSV toute division manquante, puis relancer les notebooks 00, 03 et le rendu |
| 30/12 | Aaron | Notebook de rendu complété : suivi avec ou sans rebalancement (5.7), test contre 5 000 paniers au hasard (5.8), brouillon d'e-mail Outlook sans envoi (8). Modules `src/monitoring.py` et `src/mailer.py`, contrôles dans `tests/`. Résultats des indices inchangés | Tester le brouillon sur un ordinateur Windows avec Outlook classique ; relire le texte de l'e-mail |
| | | | |

---

## 🗂️ Organisation du dépôt

```
data/raw/        Excel fourni (non versionné : le récupérer sur le Drive du cours)
data/clean/      données nettoyées, produites par le notebook 00
data/external/   divisions d'actions (stock splits), scissions et autres ajustements de prix par titre
src/             code commun, importé par tous les notebooks
  config.py        dates, devise, taux sans risque, plafond : tous les paramètres globaux
  data_loader.py   lecture de l'Excel, nettoyage, chargement des données nettoyées
  fx.py            conversions de devise
  universe.py      univers éligible (région, pays, secteurs, données suffisantes)
  factors.py       scores des styles (momentum, low vol, value)
  weighting.py     sélection et pondération
  index_engine.py  construction, rebalancement et suivi des indices ; benchmarks
  indices.py       les trois indices retenus (paramètres), définis une seule fois
  report.py        analyse complète d'un indice : benchmarks, rapports, tableaux
  calibration.py   grilles de calibration 2011-2018
  metrics.py       indicateurs de risque et de performance
  monitoring.py    suivi d'une période libre (avec ou sans rebalancement), test contre des paniers au hasard
  mailer.py        e-mail de rapport : prépare le brouillon, n'envoie jamais
  viz.py           graphiques Plotly
notebooks/
  00_nettoyage.ipynb   traitements des données, justifiés
  01_momentum.ipynb    indice Momentum : calibration 2011-2018, choix, suivi 2019-2021
  02_low_vol.ipynb     indice Low Volatility : calibration 2011-2018, choix, suivi 2019-2021
  03_value.ipynb       indice Value : règle tirée de la littérature, suivi 2019-2021
rendu/
  projet_indices.ipynb notebook de rendu (provisoire) : tout le projet, benchmarks, rapports, conclusion
outputs/         figures et tableaux produits par les notebooks
  rapport_email/   brouillon rapport_indices.eml, aperçu et pièces jointes
tests/           contrôles automatiques : python -m pytest tests -q
references.md    méthodologies et articles cités, avec liens
```

**Pour lancer** : `pip install -r requirements.txt`, placer `Data projets M1EEF - fige.xlsx` dans `data/raw/`, puis exécuter les notebooks dans l'ordre. Le notebook 00 n'est à relancer que si l'Excel ou `data/external/ajustements_titres.csv` change : les données nettoyées sont versionnées.

**E-mail** : le notebook de rendu écrit `outputs/rapport_email/rapport_indices.eml`, à ouvrir dans Outlook classique, et `apercu_email.html`, à ouvrir dans un navigateur. Sous Windows, `OUVRIR_DANS_OUTLOOK = True` (section 8 du rendu) ouvre directement le brouillon. Rien n'est jamais envoyé : on relit, on ajoute les destinataires et on envoie soi-même.

**Graphiques** : les notebooks enregistrent les graphiques en images, le seul format que GitHub affiche. Pour des graphiques interactifs (survol, zoom) dans Jupyter, remplacer `viz.setup_notebook()` par `viz.setup_notebook(interactive=True)` en haut du notebook.

---

## 📊 Résultats actuels (28/12/2018 au 30/12/2021, en euros)

| | Performance totale | Volatilité | Sharpe |
| --- | --- | --- | --- |
| Momentum | +124,8 % | 20,2 % | 1,53 |
| Low Volatility | +39,1 % | 17,9 % | 0,65 |
| Value | +34,8 % | 21,5 % | 0,48 |
| Composite S&P 500 + Stoxx 600 | +78,7 % | 20,5 % | 1,04 |
| Univers équipondéré | +87,7 % | 19,6 % | 1,19 |

---

## ✅ Répartition des tâches / À faire

- [x] Mettre en place la structure du projet Python
- [x] Nettoyage des données (notebook 00)
- [x] Calibration Momentum et Low Vol (partie 1 des notebooks 01 et 02)
- [x] Choisir les paramètres Momentum et Low Vol
- [x] Partie 2 des notebooks 01 et 02 : test 2019-2021 et rapports
- [x] Notebook 03 : indice Value
- [x] Notebook de rendu provisoire
- [x] Correction des P/B, PER et capitalisations 2020 de l'Excel
- [ ] Retrouver les 5 facteurs « non établi » (IAG, Rolls-Royce, TUI, Whitbread, Electrolux)
- [x] Préparation de l'e-mail Outlook (rapport + graphiques, sans envoi)
- [ ] Tester l'e-mail dans Outlook classique sous Windows
- [x] Suivi avec ou sans rebalancement, test contre 5 000 paniers au hasard
- [ ] Bonus éventuels : variance minimale, plafond sectoriel, régression Fama-French
- [ ] Relecture et préparation de l'oral
