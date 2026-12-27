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
| | | | |

---

## 🗂️ Organisation du dépôt

```
data/raw/        Excel fourni (non versionné : le récupérer sur le Drive du cours)
data/clean/      données nettoyées, produites par le notebook 00
src/             code commun, importé par tous les notebooks
  config.py        dates, devise, taux sans risque, plafond : tous les paramètres globaux
  data_loader.py   lecture de l'Excel, nettoyage, chargement des données nettoyées
  fx.py            conversions de devise
  universe.py      univers éligible (région, pays, secteurs, données suffisantes)
  factors.py       scores des styles (momentum, low vol, value)
  weighting.py     sélection et pondération
  index_engine.py  construction, rebalancement et suivi des indices ; benchmarks
  calibration.py   grilles de calibration 2011-2018
  metrics.py       indicateurs de risque et de performance
  viz.py           graphiques Plotly
notebooks/
  00_nettoyage.ipynb   traitements des données, justifiés
  01_momentum.ipynb    indice Momentum (partie 1 : calibration)
  02_low_vol.ipynb     indice Low Volatility (partie 1 : calibration)
  03_value.ipynb       à venir
  04_rapport.ipynb     à venir : comparaison des 3 indices, rapport, e-mail
rendu/           notebook final unique à rendre (à venir)
outputs/         figures et tableaux produits par les notebooks
references.md    méthodologies et articles cités, avec liens
```

**Pour lancer** : `pip install -r requirements.txt`, placer `Data projets M1EEF - fige.xlsx` dans `data/raw/`, puis exécuter les notebooks dans l'ordre. Le notebook 00 n'est à relancer que si l'Excel change : les données nettoyées sont versionnées.

---

## ✅ Répartition des tâches / À faire

- [x] Mettre en place la structure du projet Python
- [x] Nettoyage des données (notebook 00)
- [x] Calibration Momentum et Low Vol (partie 1 des notebooks 01 et 02)
- [ ] Choisir les paramètres Momentum et Low Vol
- [ ] Partie 2 des notebooks 01 et 02 : test 2019-2021 et rapports
- [ ] Notebook 03 : indice Value
- [ ] Notebook 04 : comparaison, rapport global, e-mail Outlook
- [ ] Notebook de rendu
