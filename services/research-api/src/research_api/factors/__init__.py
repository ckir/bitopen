"""
Factor Library - Composable factor system for quantitative research.

Factors are time-series data derived from signals, market data, and risk models.
They can be composed to build custom models and strategies.
"""

from research_api.factors.cryptanalytic import CryptanalyticFactorLibrary
from research_api.factors.market import MarketFactorLibrary
from research_api.factors.risk import RiskFactorLibrary
from research_api.factors.unified import FactorLibrary

__all__ = [
    "CryptanalyticFactorLibrary",
    "MarketFactorLibrary",
    "RiskFactorLibrary",
    "FactorLibrary",
]