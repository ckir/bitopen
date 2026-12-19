"""
Market Factor Library

Provides factors derived from market data (prices, volumes, order book).
"""

import logging
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


class MarketFactorLibrary:
    """
    Factor library for market data.
    
    Factors:
    - returns: Log returns
    - log_returns: Log returns (alias)
    - volatility: Rolling volatility
    - volume: Trading volume
    - vwap: Volume-weighted average price
    - bid_ask_spread: Bid-ask spread
    - order_flow_imbalance: Order flow imbalance
    - realized_vol: Realized volatility from high-frequency data
    """
    
    def __init__(self, db_url: str):
        self.engine: Engine = create_engine(db_url, pool_pre_ping=True)
        self._factor_methods = {
            "returns": self._returns,
            "log_returns": self._returns,
            "volatility": self._volatility,
            "volume": self._volume,
            "vwap": self._vwap,
            "bid_ask_spread": self._bid_ask_spread,
            "order_flow_imbalance": self._order_flow_imbalance,
            "realized_vol": self._realized_vol,
            "skew": self._skew,
            "kurtosis": self._kurtosis,
        }
    
    def get_factor(
        self,
        name: str,
        symbol: str,
        start: str | datetime,
        end: str | datetime | None = None,
        **kwargs: Any,
    ) -> pd.Series | pd.DataFrame:
        """Get a market factor by name."""
        if name not in self._factor_methods:
            available = ", ".join(sorted(self._factor_methods.keys()))
            raise ValueError(f"Unknown factor: {name}. Available: {available}")
        
        if isinstance(start, str):
            start = pd.Timestamp(start)
        if end is None:
            end = pd.Timestamp.now(tz="UTC")
        elif isinstance(end, str):
            end = pd.Timestamp(end)
        
        logger.info(f"Fetching market factor '{name}' for {symbol} from {start} to {end}")
        return self._factor_methods[name](symbol, start, end, **kwargs)
    
    def list_factors(self) -> list[str]:
        return sorted(self._factor_methods.keys())
    
    # --- Private factor implementations ---
    
    def _returns(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: str = "1H", **kwargs: Any) -> pd.Series:
        """Log returns at specified frequency."""
        sql = """
        SELECT timestamp, last as price
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            sql, self.engine, params={"symbol": symbol, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        # Resample to desired frequency and compute log returns
        df = df.resample(window).last()
        returns = np.log(df["price"] / df["price"].shift(1)).rename("returns")
        return returns.dropna()
    
    def _volatility(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 24, freq: str = "1H", **kwargs: Any) -> pd.Series:
        """Rolling volatility (standard deviation of returns)."""
        returns = self._returns(symbol, start, end, window=freq, **kwargs)
        vol = returns.rolling(window=window).std() * np.sqrt(24 * 365)  # Annualized
        return vol.rename("volatility")
    
    def _volume(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: str = "1H", **kwargs: Any) -> pd.Series:
        """Trading volume."""
        sql = """
        SELECT timestamp, volume
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            sql, self.engine, params={"symbol": symbol, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        return df.resample(window)["volume"].sum().rename("volume")
    
    def _vwap(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: str = "1H", **kwargs: Any) -> pd.Series:
        """Volume-weighted average price."""
        sql = """
        SELECT timestamp, last as price, volume
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            sql, self.engine, params={"symbol": symbol, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        # Compute VWAP per window
        df["pv"] = df["price"] * df["volume"]
        vwap = df.resample(window).apply(
            lambda x: (x["pv"].sum() / x["volume"].sum()) if x["volume"].sum() > 0 else np.nan
        )
        return vwap.rename("vwap")
    
    def _bid_ask_spread(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: str = "1H", **kwargs: Any) -> pd.Series:
        """Bid-ask spread (relative)."""
        sql = """
        SELECT timestamp, bid, ask
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
          AND bid IS NOT NULL AND ask IS NOT NULL
        ORDER BY timestamp
        """
        df = pd.read_sql(
            sql, self.engine, params={"symbol": symbol, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        if df.empty:
            return pd.Series(dtype=float, name="bid_ask_spread")
        
        df["spread"] = (df["ask"] - df["bid"]) / ((df["ask"] + df["bid"]) / 2)
        return df.resample(window)["spread"].mean().rename("bid_ask_spread")
    
    def _order_flow_imbalance(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: str = "1H", **kwargs: Any) -> pd.Series:
        """Order flow imbalance from trade data."""
        # Requires trade-level data (aggressor side)
        # Placeholder - would need trades table with side info
        sql = """
        SELECT timestamp, last as price, volume
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            sql, self.engine, params={"symbol": symbol, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        if df.empty:
            return pd.Series(dtype=float, name="order_flow_imbalance")
        
        # Simple proxy: price change * volume (positive = buying pressure)
        df["price_change"] = df["price"].diff()
        df["ofi"] = np.sign(df["price_change"]) * df["volume"]
        return df.resample(window)["ofi"].sum().rename("order_flow_imbalance")
    
    def _realized_vol(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 288, freq: str = "5min", **kwargs: Any) -> pd.Series:
        """Realized volatility from high-frequency returns (5-min by default)."""
        returns = self._returns(symbol, start, end, window=freq, **kwargs)
        rv = returns.rolling(window=window).apply(lambda x: np.sqrt(np.sum(x**2)) * np.sqrt(288 * 365))
        return rv.rename("realized_vol")
    
    def _skew(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 24, freq: str = "1H", **kwargs: Any) -> pd.Series:
        """Rolling skewness of returns."""
        returns = self._returns(symbol, start, end, window=freq, **kwargs)
        skew = returns.rolling(window=window).skew()
        return skew.rename("skew")
    
    def _kurtosis(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 24, freq: str = "1H", **kwargs: Any) -> pd.Series:
        """Rolling kurtosis of returns."""
        returns = self._returns(symbol, start, end, window=freq, **kwargs)
        kurt = returns.rolling(window=window).kurt()
        return kurt.rename("kurtosis")