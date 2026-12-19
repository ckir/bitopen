"""
Research API - Jupyter-native workspace for cryptographic risk platform.

Provides:
- Factor library for cryptanalytic, market, and risk factors
- MLflow model registry for signal models
- Data access layer for TimescaleDB and MinIO
- Jupyter kernel gateway integration
"""

from research_api.factors import (
    CryptanalyticFactorLibrary,
    MarketFactorLibrary,
    RiskFactorLibrary,
    FactorLibrary,
)
from research_api.model_registry import ModelRegistry
from research_api.data_access import DataAccessLayer

__all__ = [
    "CryptanalyticFactorLibrary",
    "MarketFactorLibrary",
    "RiskFactorLibrary",
    "FactorLibrary",
    "ModelRegistry",
    "DataAccessLayer",
]

__version__ = "0.1.0"