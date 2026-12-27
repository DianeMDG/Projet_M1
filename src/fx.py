"""Conversion de devises.

Le fichier fournit les paires EURUSD, EURGBP, EURJPY, EURCNY, EURCAD pour tous les jours
calendaires. Toute conversion passe par l'euro :

    prix en devise c = prix en EUR × EURc,   avec   prix en EUR = prix en USD / EURUSD.

Les prix des titres du Stoxx 600 sont déjà en EUR, ceux du S&P 500 en USD.
"""
from __future__ import annotations

import pandas as pd

from .config import SUPPORTED_CURRENCIES


def eur_to(fx: pd.DataFrame, currency: str) -> pd.Series:
    """Nombre d'unités de `currency` pour 1 EUR, jour par jour."""
    currency = currency.upper()
    if currency not in SUPPORTED_CURRENCIES:
        raise ValueError(f"Devise {currency} non disponible ; choisir parmi {SUPPORTED_CURRENCIES}")
    if currency == "EUR":
        return pd.Series(1.0, index=fx.index, name="EUREUR")
    return fx[f"EUR{currency}"]


def conversion_factor(fx: pd.DataFrame, from_ccy: str, to_ccy: str) -> pd.Series:
    """Facteur multiplicatif pour passer de `from_ccy` à `to_ccy`, jour par jour."""
    return eur_to(fx, to_ccy) / eur_to(fx, from_ccy)


def convert_prices(prices: pd.DataFrame, price_ccy: pd.Series, fx: pd.DataFrame,
                   to_ccy: str) -> pd.DataFrame:
    """Convertit un tableau de prix (dates × tickers) dans la devise `to_ccy`.

    `price_ccy` donne la devise de chaque colonne ("EUR" ou "USD").
    """
    fx = fx.reindex(prices.index).ffill()
    out = prices.copy()
    for ccy in price_ccy.reindex(prices.columns).unique():
        cols = price_ccy.index[price_ccy == ccy].intersection(prices.columns)
        out[cols] = prices[cols].mul(conversion_factor(fx, ccy, to_ccy), axis=0)
    return out


def convert_series(series: pd.Series, from_ccy: str, fx: pd.DataFrame, to_ccy: str) -> pd.Series:
    """Convertit une série (indice de référence, par exemple) dans `to_ccy`."""
    fx = fx.reindex(series.index).ffill()
    return series * conversion_factor(fx, from_ccy, to_ccy)
