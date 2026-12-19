"""
Unified Factor Library - Single entry point for all factor types.

This module provides the FactorLibrary class that combines cryptanalytic,
market, and risk factors into a unified interface.
"""

import logging
from datetime import datetime
from typing import Any

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


class FactorLibrary:
    """
    Unified factor library combining all factor types.
    
    Provides single entry point for cryptanalytic, market, and risk factors.
    Uses lazy imports to avoid circular dependencies.
    """
    
    def __init__(self, db_or_engine: Engine | str):
        if isinstance(db_or_engine, Engine):
            self.engine: Engine = db_or_engine
        else:
            self.engine: Engine = create_engine(db_or_engine, pool_pre_ping=True)
        self._cryptanalytic = None
        self._market = None
        self._risk = None
    
    @property
    def cryptanalytic(self):
        """Lazy load cryptanalytic factor library."""
        if self._cryptanalytic is None:
            from research_api.factors.cryptanalytic import CryptanalyticFactorLibrary
            self._cryptanalytic = CryptanalyticFactorLibrary(self.engine)
        return self._cryptanalytic
    
    @property
    def market(self):
        """Lazy load market factor library."""
        if self._market is None:
            from research_api.factors.market import MarketFactorLibrary
            self._market = MarketFactorLibrary(self.engine)
        return self._market
    
    @property
    def risk(self):
        """Lazy load risk factor library."""
        if self._risk is None:
            from research_api.factors.risk import RiskFactorLibrary
            self._risk = RiskFactorLibrary(self.engine)
        return self._risk
    
    def get_factor(
        self,
        name: str,
        curve: str | None = None,
        symbol: str | None = None,
        start: str | datetime | None = None,
        end: str | datetime | None = None,
        **kwargs: Any,
    ) -> pd.Series | pd.DataFrame:
        """
        Get factor from any library.
        
        Args:
            name: Factor name (prefixed with library: cryptanalytic_, market_, risk_)
            curve: Curve for cryptanalytic factors
            symbol: Symbol for market/risk factors
            start: Start date
            end: End date
            
        Returns:
            Factor time series
        """
        if name.startswith("cryptanalytic_") or curve is not None:
            if curve is None:
                raise ValueError("curve required for cryptanalytic factors")
            return self.cryptanalytic.get_factor(
                name.replace("cryptanalytic_", ""), curve, start, end, **kwargs
            )
        elif name.startswith("market_") or (symbol is not None and name in self.market.list_factors()):
            if symbol is None:
                raise ValueError("symbol required for market factors")
            return self.market.get_factor(
                name.replace("market_", ""), symbol, start, end, **kwargs
            )
        elif name.startswith("risk_") or (symbol is not None and name in self.risk.list_factors()):
            if symbol is None:
                raise ValueError("symbol required for risk factors")
            return self.risk.get_factor(
                name.replace("risk_", ""), symbol, start, end, **kwargs
            )
        else:
            # Try each library
            for lib_name, lib in [
                ("cryptanalytic", self.cryptanalytic),
                ("market", self.market),
                ("risk", self.risk),
            ]:
                if name in lib.list_factors():
                    if lib_name == "cryptanalytic":
                        if curve is None:
                            raise ValueError("curve required for cryptanalytic factors")
                        return lib.get_factor(name, curve, start, end, **kwargs)
                    else:
                        if symbol is None:
                            raise ValueError(f"symbol required for {lib_name} factors")
                        return lib.get_factor(name, symbol, start, end, **kwargs)
            
            raise ValueError(
                f"Unknown factor: {name}. "
                "Specify curve for cryptanalytic factors or symbol for market/risk factors."
            )
    
    def list_all_factors(self) -> dict[str, list[str]]:
        """List all available factors grouped by library."""
        return {
            "cryptanalytic": self.cryptanalytic.list_factors(),
            "market": self.market.list_factors(),
            "risk": self.risk.list_factors(),
        }