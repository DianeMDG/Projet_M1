"""Les trois indices retenus, définis une seule fois.

Les notebooks 01, 02, 03 et le notebook de rendu importent ces définitions : changer un
paramètre ici le change partout. Les choix sont justifiés dans les notebooks 01 et 02
(calibration 2011-2018) et 03 (littérature).
"""
from .factors import low_vol_score, momentum_score, positive_momentum_filter, value_score
from .config import YEAR
from .index_engine import IndexSpec

# Momentum : méthode MSCI (6 + 12 mois hors dernier mois, ajusté de la volatilité), confirmée
# par la calibration comme la combinaison la plus stable entre apprentissage et validation.
# 10 % de l'univers (≈ 100 titres), équipondéré, tampon : un titre reste tant qu'il est dans
# les 20 % meilleurs.
MOMENTUM = IndexSpec(
    name="Momentum",
    factor=momentum_score, factor_params={"horizons": (6, 12), "vol_window": YEAR},
    pct=0.10, weighting="equal", buffer=1.0,
)

# Low Volatility : méthode S&P 500 Low Volatility (≈ 100 titres les moins volatils sur un an,
# soit 246 séances communes aux deux marchés, pondérés par l'inverse de la volatilité).
LOW_VOL = IndexSpec(
    name="Low Volatility",
    factor=low_vol_score, factor_params={"window": YEAR},
    pct=0.10, weighting="inv_vol",
)

# Value : composite B/P, E/P, rendement du dividende, neutre par secteur × région ; les 20 %
# meilleurs de chaque secteur, pondérés par capitalisation × score, plafond 5 %.
VALUE = IndexSpec(
    name="Value",
    factor=value_score, factor_params={"metrics": ("BP", "EP", "DY"), "neutralize": "sector_region"},
    pct=0.20, select_within="bics1", weighting="cap_score",
)

# Variante : Value sans les titres dont le cours baisse depuis un an (pièges à valeur).
VALUE_MOM_FILTER = VALUE.with_(name="Value (filtre momentum)", extra_filters=[positive_momentum_filter])

ALL = {"Momentum": MOMENTUM, "Low Volatility": LOW_VOL, "Value": VALUE}
