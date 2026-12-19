"""
Market Factor Library

Provides factors derived from market data (prices, volumes, order book).
"""

import logging
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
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
    
    def __init__(self, db_or_engine: Engine | str):
        if isinstance(db_or_engine, Engine):
            self.engine: Engine = db_or_engine
        else:
            self.engine: Engine = create_engine(db_or_engine, pool_pre_ping=True)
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
    
    @staticmethod
    def _bucket_interval(freq: str) -> str:
        """Convert a pandas frequency string into a PostgreSQL interval string."""
        seconds = int(pd.Timedelta(freq).total_seconds())
        return f"{seconds} seconds"

    @staticmethod
    def _periods_per_year(freq: str) -> float:
        """Derive annualization periods per year from a pandas frequency string."""
        return float(pd.Timedelta("365D") / pd.Timedelta(freq))

    @staticmethod
    def _build_exchange_filter(
        exchange: str | None, params: dict[str, Any]
    ) -> str:
        """Append optional exchange filter to query params."""
        if exchange is not None:
            params["exchange"] = exchange
            return "AND exchange = :exchange"
        return ""

    def _returns(
        self,
        symbol: str,
        start: pd.Timestamp,
        end: pd.Timestamp,
        window: str = "1h",
        exchange: str | None = None,
        **kwargs: Any,
    ) -> pd.Series:
        """Log returns at specified frequency."""
        params: dict[str, Any] = {
            "symbol": symbol,
            "start": start,
            "end": end,
            "bucket": self._bucket_interval(window),
        }
        exchange_filter = self._build_exchange_filter(exchange, params)
        sql = f"""
        SELECT time_bucket(CAST(:bucket AS interval), timestamp) AS timestamp,
               LAST(last, timestamp) AS price
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
          {exchange_filter}
        GROUP BY 1
        ORDER BY 1
        """
        df = pd.read_sql(
            text(sql), self.engine, params=params,
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        returns = np.log(df["price"] / df["price"].shift(1)).rename("returns")
        return returns.dropna()
    
    def _volatility(
        self,
        symbol: str,
        start: pd.Timestamp,
        end: pd.Timestamp,
        window: int = 24,
        freq: str = "1h",
        **kwargs: Any,
    ) -> pd.Series:
        """Rolling volatility (standard deviation of returns)."""
        returns = self._returns(symbol, start, end, window=freq, **kwargs)
        periods_per_year = self._periods_per_year(freq)
        vol = returns.rolling(window=window).std() * np.sqrt(periods_per_year)
        return vol.rename("volatility")
    
    def _volume(
        self,
        symbol: str,
        start: pd.Timestamp,
        end: pd.Timestamp,
        window: str = "1h",
        exchange: str | None = None,
        **kwargs: Any,
    ) -> pd.Series:
        """Trading volume."""
        params: dict[str, Any] = {
            "symbol": symbol,
            "start": start,
            "end": end,
            "bucket": self._bucket_interval(window),
        }
        exchange_filter = self._build_exchange_filter(exchange, params)
        sql = f"""
        SELECT time_bucket(CAST(:bucket AS interval), timestamp) AS timestamp,
               SUM(volume) AS volume
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
          {exchange_filter}
        GROUP BY 1
        ORDER BY 1
        """
        df = pd.read_sql(
            text(sql), self.engine, params=params,
            index_col="timestamp", parse_dates=["timestamp"]
        )
        return df["volume"].rename("volume")
    
    def _vwap(
        self,
        symbol: str,
        start: pd.Timestamp,
        end: pd.Timestamp,
        window: str = "1h",
        exchange: str | None = None,
        **kwargs: Any,
    ) -> pd.Series:
        """Volume-weighted average price."""
        params: dict[str, Any] = {
            "symbol": symbol,
            "start": start,
            "end": end,
            "bucket": self._bucket_interval(window),
        }
        exchange_filter = self._build_exchange_filter(exchange, params)
        sql = f"""
        SELECT time_bucket(CAST(:bucket AS interval), timestamp) AS timestamp,
               SUM(last * volume) / NULLIF(SUM(volume), 0) AS vwap
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
          {exchange_filter}
        GROUP BY 1
        ORDER BY 1
        """
        df = pd.read_sql(
            text(sql), self.engine, params=params,
            index_col="timestamp", parse_dates=["timestamp"]
        )
        return df["vwap"].rename("vwap")
    
    def _bid_ask_spread(
        self,
        symbol: str,
        start: pd.Timestamp,
        end: pd.Timestamp,
        window: str = "1h",
        exchange: str | None = None,
        **kwargs: Any,
    ) -> pd.Series:
        """Bid-ask spread (relative)."""
        params: dict[str, Any] = {"symbol": symbol, "start": start, "end": end}
        exchange_filter = self._build_exchange_filter(exchange, params)
        sql = f"""
        SELECT timestamp, bid, ask
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
          AND bid IS NOT NULL AND ask IS NOT NULL
          {exchange_filter}
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params=params,
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        if df.empty:
            return pd.Series(dtype=float, name="bid_ask_spread")
        
        df["spread"] = (df["ask"] - df["bid"]) / ((df["ask"] + df["bid"]) / 2)
        return df.resample(window)["spread"].mean().rename("bid_ask_spread")
    
    def _order_flow_imbalance(
        self,
        symbol: str,
        start: pd.Timestamp,
        end: pd.Timestamp,
        window: str = "1h",
        exchange: str | None = None,
        **kwargs: Any,
    ) -> pd.Series:
        """Order flow imbalance from trade data."""
        # Requires trade-level data (aggressor side)
        # Placeholder - would need trades table with side info
        params: dict[str, Any] = {"symbol": symbol, "start": start, "end": end}
        exchange_filter = self._build_exchange_filter(exchange, params)
        sql = f"""
        SELECT timestamp, last as price, volume
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
          {exchange_filter}
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params=params,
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
        periods_per_year = self._periods_per_year(freq)
        rv = returns.rolling(window=window).apply(
            lambda x: np.sqrt(np.sum(x**2)) * np.sqrt(periods_per_year / window)
        )
        return rv.rename("realized_vol")
    
    def _skew(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 24, freq: str = "1h", **kwargs: Any) -> pd.Series:
        """Rolling skewness of returns."""
        returns = self._returns(symbol, start, end, window=freq, **kwargs)
        skew = returns.rolling(window=window).skew()
        return skew.rename("skew")
    
    def _kurtosis(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 24, freq: str = "1h", **kwargs: Any) -> pd.Series:
        """Rolling kurtosis of returns."""
        returns = self._returns(symbol, start, end, window=freq, **kwargs)
        kurt = returns.rolling(window=window).kurt()
        return kurt.rename("kurtosis")