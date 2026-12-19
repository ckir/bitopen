"""Data providers for backtest engine"""

from datetime import datetime, timedelta
from typing import Optional, List
import pandas as pd
import numpy as np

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
        """Load signals from database or generate synthetic"""
        # Generate synthetic signals for testing
        np.random.seed(42)
        base_date = datetime(2026, 1, 1)
        for i in range(100):
            self._signal_cache.append(Signal(
                signal_id=f"sig-{i}",
                timestamp=base_date + timedelta(days=i * 3.65),
                curve="secp256k1" if i % 2 == 0 else "p256",
                break_prob_1y=max(0, min(1, 0.1 + np.random.normal(0, 0.15))),
                break_prob_5y=max(0, min(1, 0.05 + np.random.normal(0, 0.1))),
                expected_constant=2.8 + np.random.normal(0, 0.3),
                confidence=max(0.3, min(1, 0.7 + np.random.normal(0, 0.15))),
                evidence_ids=[f"ev-{i}-{j}" for j in range(np.random.randint(1, 4))],
                model_version="heuristic-v1"
            ))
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
        """Load market data from database or generate synthetic"""
        # Generate synthetic market data for testing
        np.random.seed(42)
        dates = pd.date_range('2026-01-01', periods=365, freq='D')
        
        # BTC-USD
        btc_returns = np.random.normal(0.0002, 0.015, 365)
        btc_prices = 50000 * (1 + pd.Series(btc_returns, index=dates)).cumprod()
        
        # ETH-USD
        eth_returns = np.random.normal(0.0003, 0.02, 365)
        eth_prices = 3000 * (1 + pd.Series(eth_returns, index=dates)).cumprod()
        
        # QRL-USD
        qrl_returns = np.random.normal(0.0001, 0.03, 365)
        qrl_prices = 1.0 * (1 + pd.Series(qrl_returns, index=dates)).cumprod()
        
        # Combine into single DataFrame with symbol column
        frames = []
        for symbol, prices in [("BTC-USD", btc_prices), ("ETH-USD", eth_prices), ("QRL-USD", qrl_prices)]:
            df = pd.DataFrame({
                'open': prices * 0.999,
                'high': prices * 1.005,
                'low': prices * 0.995,
                'close': prices,
                'volume': np.random.uniform(1000, 10000, 365)
            }, index=dates)
            df['symbol'] = symbol
            frames.append(df)
        
        self._market_cache = pd.concat(frames).sort_index()
        self._loaded = True


class BacktestDataProvider:
    """Unified data provider for backtest engine"""
    
    def __init__(self, config: BacktestConfig):
        self.config = config
        self.signals = SignalProvider(config)
        self.market_data = MarketDataProvider(config)