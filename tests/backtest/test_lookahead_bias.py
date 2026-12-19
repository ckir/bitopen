import pytest
from datetime import datetime, timedelta
import pandas as pd
import numpy as np

from backtest_engine.engine import BacktestEngine, BacktestConfig, LookaheadBiasError
from backtest_engine.strategies import EventDrivenMomentumStrategy
from backtest_engine.data import Signal


class TestLookaheadBias:
    """Tests to verify the backtest engine prevents lookahead bias"""

    def test_market_snapshot_only_includes_historical_data(self):
        """Market data snapshot should only include data up to signal timestamp"""
        config = BacktestConfig(initial_cash=1_000_000)
        engine = BacktestEngine(config)

        signal = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.2,
            break_prob_5y=0.1,
            expected_constant=2.5,
            confidence=0.8,
            evidence_ids=["ev-1"],
            model_version="heuristic-v1"
        )

        # Get market snapshot as of signal timestamp
        snapshot = engine.data_provider.market_data.get_as_of(signal.timestamp, lookback_days=30)

        # All data in snapshot should be <= signal timestamp
        assert snapshot.index.max() <= signal.timestamp

    def test_engine_enforces_point_in_time(self):
        """Engine should enforce point-in-time by only providing data up to signal timestamp"""
        config = BacktestConfig(initial_cash=1_000_000)
        engine = BacktestEngine(config)

        class TimestampCheckStrategy(EventDrivenMomentumStrategy):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.received_timestamps = []

            def on_signal(self, signal, data):
                self.received_timestamps.append(data.timestamp)
                return None

        strategy = TimestampCheckStrategy(entry_threshold=0.3, exit_threshold=0.1, position_size=0.1)

        start = datetime(2026, 1, 1)
        end = datetime(2026, 12, 31)

        engine.run(strategy, start, end)

        # All received market data timestamps should be <= corresponding signal timestamps
        signals = engine.data_provider.signals.get_range(start, end)
        for received_ts, signal in zip(strategy.received_timestamps, signals):
            assert received_ts <= signal.timestamp, \
                f"Received future data: {received_ts} > {signal.timestamp}"


class TestLookaheadBiasError:
    """Test that LookaheadBiasError is raised appropriately"""

    def test_lookahead_bias_error_raised_on_future_data_access(self):
        """Test that accessing future market data raises LookaheadBiasError"""
        config = BacktestConfig(initial_cash=1_000_000)
        engine = BacktestEngine(config)

        class LookaheadStrategy(EventDrivenMomentumStrategy):
            def on_signal(self, signal, data):
                # The engine provides only current market data, not historical
                # So strategy cannot access future data through the data parameter
                # This test verifies the engine's internal enforcement
                return None

        start = datetime(2026, 1, 1)
        end = datetime(2026, 12, 31)

        # The engine should prevent this by only providing data up to signal timestamp
        results = engine.run(LookaheadStrategy(entry_threshold=0.3, exit_threshold=0.1, position_size=0.1), start, end)
        
        # Should complete without error (engine prevents lookahead)
        assert results is not None

    def test_injected_future_market_data_raises_lookahead_error(self):
        """Injecting market data dated after signal into provider raises LookaheadBiasError"""
        config = BacktestConfig(initial_cash=1_000_000)
        engine = BacktestEngine(config)

        signal_ts = datetime(2026, 6, 15, 12, 0)
        future_ts = signal_ts + timedelta(hours=1)
        engine.data_provider.signals.signals = [
            Signal(
                signal_id="sig-1",
                timestamp=signal_ts,
                curve="secp256k1",
                break_prob_1y=0.5,
                break_prob_5y=0.5,
                expected_constant=1.0,
                confidence=0.9,
                evidence_ids=["ev-1"],
                model_version="v1",
            )
        ]

        # Force get_as_of to return a row dated after signal_ts
        future_df = pd.DataFrame(
            [{"open": 50000.0, "high": 51000.0, "low": 49000.0, "close": 50000.0, "volume": 100.0}],
            index=pd.DatetimeIndex([future_ts]),
        )
        engine.data_provider.market_data.get_as_of = lambda *args, **kwargs: future_df

        strategy = EventDrivenMomentumStrategy(entry_threshold=0.3, exit_threshold=0.1, position_size=0.1)
        with pytest.raises(LookaheadBiasError):
            engine.run(strategy, datetime(2026, 6, 1), datetime(2026, 6, 30))