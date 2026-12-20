"""Data providers for backtest engine"""

from datetime import datetime, timedelta, timezone
from typing import Optional, List
import pandas as pd
from sqlalchemy import create_engine, text

from .data import Signal, MarketData
from .config import BacktestConfig


class SignalProvider:
    """Provides historical signals from TimescaleDB or cache"""
    
    def __init__(self, config: BacktestConfig):
        self.config = config
        self._signal_cache: List[Signal] = []
        self._loaded = False

    @property
    def signals(self) -> List[Signal]:
        if not self._loaded:
            self._load_signals()
        return self._signal_cache

    @signals.setter
    def signals(self, value: List[Signal]):
        self._signal_cache = list(value)
        self._loaded = True

    def get_range(self, start: datetime, end: datetime, end_inclusive: bool = True) -> List[Signal]:
        """Get all signals in date range"""
        # In production, this would query TimescaleDB
        # For now, return cached or generated signals
        if not self._loaded:
            self._load_signals()

        if end_inclusive:
            return [
                s for s in self._signal_cache
                if start <= s.timestamp <= end
            ]
        return [
            s for s in self._signal_cache
            if start <= s.timestamp < end
        ]

    def _load_signals(self):
        """Load signals from TimescaleDB `signals` table."""
        engine = create_engine(self.config.timescaledb_url)
        query = text(
            """
            SELECT
                signal_id,
                timestamp,
                curve,
                break_prob_1y,
                break_prob_5y,
                expected_constant,
                confidence,
                evidence_ids,
                model_version
            FROM signals
            ORDER BY timestamp ASC
            """
        )
        with engine.connect() as conn:
            rows = conn.execute(query).mappings().all()

        self._signal_cache = [
            Signal(
                signal_id=str(row["signal_id"]),
                timestamp=(
                    row["timestamp"].astimezone(timezone.utc).replace(tzinfo=None)
                    if getattr(row["timestamp"], "tzinfo", None) is not None
                    else row["timestamp"]
                ),
                curve=str(row["curve"]),
                break_prob_1y=float(row["break_prob_1y"]),
                break_prob_5y=float(row["break_prob_5y"]),
                expected_constant=float(row["expected_constant"]),
                confidence=float(row["confidence"]),
                evidence_ids=list(row["evidence_ids"] or []),
                model_version=str(row["model_version"]),
            )
            for row in rows
        ]
        self._loaded = True


class MarketDataProvider:
    """Provides point-in-time market data from TimescaleDB or market-data-service gRPC"""
    
    def __init__(self, config: BacktestConfig):
        self.config = config
        self._market_cache: pd.DataFrame = pd.DataFrame()
        self._loaded = False

    def get_as_of(self, timestamp: datetime, lookback_days: int = 252) -> pd.DataFrame:
        """
        Get market data snapshot as of a specific timestamp.
        CRITICAL: Only returns data with index <= timestamp (point-in-time enforcement)
        """
        if not self._loaded:
            self._load_market_data()

        # Filter to data up to timestamp (point-in-time)
        cutoff = timestamp
        snapshot = self._market_cache[self._market_cache.index <= cutoff].copy()
        
        # Limit lookback window
        start = timestamp - timedelta(days=lookback_days)
        snapshot = snapshot[snapshot.index >= start]
        
        return snapshot

    def get_latest(self, symbol: str, as_of: datetime) -> Optional[MarketData]:
        """Get latest market data point for a symbol as of timestamp"""
        snapshot = self.get_as_of(as_of, lookback_days=1)
        symbol_data = snapshot[snapshot['symbol'] == symbol] if 'symbol' in snapshot.columns else snapshot
        
        if symbol_data.empty:
            return None
        
        latest = symbol_data.iloc[-1]
        return MarketData(
            timestamp=latest.name.to_pydatetime() if hasattr(latest.name, 'to_pydatetime') else latest.name,
            symbol=symbol,
            open=latest.get('open', latest['close']),
            high=latest.get('high', latest['close']),
            low=latest.get('low', latest['close']),
            close=latest['close'],
            volume=latest.get('volume', 0)
        )

    def _load_market_data(self):
        """Load market data from TimescaleDB `market_ticks_1m` view (falling back to `market_ticks`)."""
        engine = create_engine(self.config.timescaledb_url)
        mv_query = text(
            """
            SELECT
                bucket AS timestamp,
                symbol,
                open,
                high,
                low,
                close,
                volume
            FROM market_ticks_1m
            ORDER BY bucket ASC
            """
        )
        raw_query = text(
            """
            SELECT
                timestamp,
                symbol,
                last AS open,
                last AS high,
                last AS low,
                last AS close,
                volume
            FROM market_ticks
            ORDER BY timestamp ASC
            """
        )
        try:
            with engine.connect() as conn:
                rows = conn.execute(mv_query).mappings().all()
        except Exception:
            with engine.connect() as conn:
                rows = conn.execute(raw_query).mappings().all()

        if not rows:
            self._market_cache = pd.DataFrame(
                columns=["symbol", "open", "high", "low", "close", "volume"]
            )
            self._loaded = True
            return

        df = pd.DataFrame([dict(r) for r in rows])
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.tz_localize(None)
        df = df.set_index("timestamp").sort_index()
        self._market_cache = df
        self._loaded = True


class BacktestDataProvider:
    """Unified data provider for backtest engine"""
    
    def __init__(self, config: BacktestConfig):
        self.config = config
        self.signals = SignalProvider(config)
        self.market_data = MarketDataProvider(config)