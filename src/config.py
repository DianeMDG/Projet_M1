"""Paramètres globaux du projet.

Tout ce qui peut changer d'une exécution à l'autre (dates, devise, taux sans risque,
chemins) est centralisé ici : les notebooks importent ces valeurs au lieu de les
réécrire.
"""
from pathlib import Path

import pandas as pd

# --------------------------------------------------------------------------- chemins
ROOT = Path(__file__).resolve().parents[1]
RAW_XLSX = ROOT / "data" / "raw" / "Data projets M1EEF - fige.xlsx"
CLEAN_DIR = ROOT / "data" / "clean"
ADJUSTMENTS_CSV = ROOT / "data" / "external" / "ajustements_titres.csv"   # divisions, scissions, etc.
OUTPUT_DIR = ROOT / "outputs"

# --------------------------------------------------------------------------- dates
# Début des prix utilisables, imposé par l'énoncé (« price data from 01/04/2010 »).
PRICE_START = pd.Timestamp("2010-04-01")

# Dates de construction / rebalancement imposées par l'énoncé.
REBAL_DATES = [pd.Timestamp("2018-12-28"), pd.Timestamp("2019-12-30"), pd.Timestamp("2020-12-30")]
TRACK_END = pd.Timestamp("2021-12-31")   # le 31/12/2021 n'est pas un jour commun : suivi jusqu'au 30/12/2021

# Bonus : les prix vont jusqu'au 28/10/2022. On prolonge le suivi hors énoncé avec un
# rebalancement au 30/12/2021 (prix 2021 ; pas de qualitatif 2021, la Value garde celui de 2020).
BONUS_REBAL = pd.Timestamp("2021-12-30")
BONUS_END = pd.Timestamp("2022-10-28")

# Dates de qualitatif disponibles : la date t utilise le dernier jeu publié à ou avant t.
FUNDAMENTAL_DATES = {
    2018: pd.Timestamp("2018-12-28"),
    2019: pd.Timestamp("2019-12-30"),
    2020: pd.Timestamp("2020-12-30"),
}

# Rebalancements de la calibration (facteurs de prix seulement) : fin de chaque année.
# Le premier est fin 2011 car un momentum 12 mois a besoin d'un an d'historique depuis avril 2010.
CALIB_TRAIN_REBAL = [pd.Timestamp(f"{y}-12-30") for y in range(2011, 2015)]   # suivi 2012-2015
CALIB_VALID_REBAL = [pd.Timestamp(f"{y}-12-30") for y in range(2015, 2018)]   # suivi 2016-2018
CALIB_END = pd.Timestamp("2018-12-28")

# --------------------------------------------------------------------------- conventions
BASE_CURRENCY = "EUR"          # devise de référence du rapport
RISK_FREE_RATE = 0.0           # taux sans risque annuel : approximation de l'€STR (≈ -0,5 % sur 2019-2021)
# Calendrier : on ne garde que les jours où les deux marchés sont ouverts (voir data_loader).
# Il y en a environ 246 par an : c'est le nombre de séances d'une année, utilisé pour les
# fenêtres (1 an = 246 séances) et pour annualiser les rendements et volatilités.
TRADING_DAYS = 246
YEAR = TRADING_DAYS
MONTH = TRADING_DAYS / 12
MAX_WEIGHT = 0.05              # plafond par titre (pratique MSCI / S&P)
FFILL_LIMIT = 5                # jours de report maximal d'un prix manquant

SUPPORTED_CURRENCIES = ["EUR", "USD", "GBP", "JPY", "CNY", "CAD"]
