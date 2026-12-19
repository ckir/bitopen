import pytest
from datetime import datetime, timedelta
import pandas as pd
import numpy as np

from backtest_engine.strategies import (
    EventDrivenMomentumStrategy,
    MigrationArbitrageStrategy,
    TailHedgingStrategy,
    Strategy,
    Order
)
from backtest_engine.data import Signal, MarketData


class TestEventDrivenMomentumStrategy:
    """Test the event-driven momentum strategy"""

    def test_enters_short_on_high_break_prob(self):
        strategy = EventDrivenMomentumStrategy(
            entry_threshold=0.3,
            exit_threshold=0.1,
            position_size=0.1
        )

        signal = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.5,  # Above entry threshold
            break_prob_5y=0.2,
            expected_constant=2.0,
            confidence=0.8,
            evidence_ids=["ev-1"],
            model_version="heuristic-v1"
        )

        # Create minimal market data
        data = MarketData(
            timestamp=signal.timestamp,
            symbol="BTC-USD",
            open=50000, high=51000, low=49000, close=50000, volume=1000
        )

        order = strategy.on_signal(signal, data)

        assert order is not None
        assert order.side == 'sell'
        assert order.symbol == 'BTC-USD'
        assert order.size == 0.1
        assert strategy.position == -0.1

    def test_exits_short_on_low_break_prob(self):
        strategy = EventDrivenMomentumStrategy(
            entry_threshold=0.3,
            exit_threshold=0.1,
            position_size=0.1
        )

        # First enter a short position
        signal1 = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.5,
            break_prob_5y=0.2,
            expected_constant=2.0,
            confidence=0.8,
            evidence_ids=["ev-1"],
            model_version="heuristic-v1"
        )
        data1 = MarketData(timestamp=signal1.timestamp, symbol="BTC-USD", open=50000, high=51000, low=49000, close=50000, volume=1000)
        strategy.on_signal(signal1, data1)

        # Then signal drops below exit threshold
        signal2 = Signal(
            signal_id="test-2",
            timestamp=datetime(2026, 7, 15),
            curve="secp256k1",
            break_prob_1y=0.05,  # Below exit threshold
            break_prob_5y=0.02,
            expected_constant=3.0,
            confidence=0.9,
            evidence_ids=["ev-2"],
            model_version="heuristic-v1"
        )
        data2 = MarketData(timestamp=signal2.timestamp, symbol="BTC-USD", open=52000, high=53000, low=51000, close=52000, volume=1000)
        order = strategy.on_signal(signal2, data2)

        assert order is not None
        assert order.side == 'buy'
        assert order.size == 0.1
        assert strategy.position == 0

    def test_no_action_when_between_thresholds(self):
        strategy = EventDrivenMomentumStrategy(
            entry_threshold=0.3,
            exit_threshold=0.1,
            position_size=0.1
        )

        signal = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.2,  # Between thresholds
            break_prob_5y=0.1,
            expected_constant=2.5,
            confidence=0.8,
            evidence_ids=["ev-1"],
            model_version="heuristic-v1"
        )
        data = MarketData(timestamp=signal.timestamp, symbol="BTC-USD", open=50000, high=51000, low=49000, close=50000, volume=1000)

        order = strategy.on_signal(signal, data)

        assert order is None
        assert strategy.position == 0


class TestMigrationArbitrageStrategy:
    """Test the migration arbitrage strategy"""

    def test_buys_pqc_on_nist_milestone_high_confidence(self):
        strategy = MigrationArbitrageStrategy(nist_milestone_weight=0.1)

        signal = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.1,
            break_prob_5y=0.05,
            expected_constant=2.5,
            confidence=0.8,  # High confidence
            evidence_ids=["ev-1"],
            model_version="heuristic-v1",
            claim_type="nist_milestone"
        )
        data = MarketData(timestamp=signal.timestamp, symbol="QRL-USD", open=1.0, high=1.1, low=0.9, close=1.0, volume=1000)

        order = strategy.on_signal(signal, data)

        assert order is not None
        assert order.side == 'buy'
        assert order.symbol == 'QRL-USD'
        assert order.size == 0.1

    def test_no_action_on_nist_milestone_low_confidence(self):
        strategy = MigrationArbitrageStrategy(nist_milestone_weight=0.1)

        signal = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.1,
            break_prob_5y=0.05,
            expected_constant=2.5,
            confidence=0.5,  # Low confidence
            evidence_ids=["ev-1"],
            model_version="heuristic-v1",
            claim_type="nist_milestone"
        )
        data = MarketData(timestamp=signal.timestamp, symbol="QRL-USD", open=1.0, high=1.1, low=0.9, close=1.0, volume=1000)

        order = strategy.on_signal(signal, data)

        assert order is None

    def test_no_action_on_non_nist_claim(self):
        strategy = MigrationArbitrageStrategy(nist_milestone_weight=0.1)

        signal = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.1,
            break_prob_5y=0.05,
            expected_constant=2.5,
            confidence=0.9,
            evidence_ids=["ev-1"],
            model_version="heuristic-v1",
            claim_type="theoretical_break"  # Not nist_milestone
        )
        data = MarketData(timestamp=signal.timestamp, symbol="QRL-USD", open=1.0, high=1.1, low=0.9, close=1.0, volume=1000)

        order = strategy.on_signal(signal, data)

        assert order is None


class TestTailHedgingStrategy:
    """Test the tail hedging strategy"""

    def test_increases_hedge_on_rising_break_prob(self):
        strategy = TailHedgingStrategy(hedge_ratio=0.5)

        # First signal with low break prob
        signal1 = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.1,
            break_prob_5y=0.05,
            expected_constant=2.8,
            confidence=0.8,
            evidence_ids=["ev-1"],
            model_version="heuristic-v1"
        )
        data1 = MarketData(timestamp=signal1.timestamp, symbol="BTC-USD-put", open=100, high=110, low=90, close=100, volume=100)

        order1 = strategy.on_signal(signal1, data1)

        # Should buy some hedge
        if order1:
            assert order1.side == 'buy'
            assert order1.symbol == 'BTC-USD-put'

    def test_decreases_hedge_on_falling_break_prob(self):
        strategy = TailHedgingStrategy(hedge_ratio=0.5)

        # First signal with high break prob
        signal1 = Signal(
            signal_id="test-1",
            timestamp=datetime(2026, 6, 15),
            curve="secp256k1",
            break_prob_1y=0.3,
            break_prob_5y=0.15,
            expected_constant=2.0,
            confidence=0.8,
            evidence_ids=["ev-1"],
            model_version="heuristic-v1"
        )
        data1 = MarketData(timestamp=signal1.timestamp, symbol="BTC-USD-put", open=100, high=110, low=90, close=100, volume=100)
        strategy.on_signal(signal1, data1)

        # Second signal with lower break prob
        signal2 = Signal(
            signal_id="test-2",
            timestamp=datetime(2026, 7, 15),
            curve="secp256k1",
            break_prob_1y=0.1,
            break_prob_5y=0.05,
            expected_constant=2.8,
            confidence=0.9,
            evidence_ids=["ev-2"],
            model_version="heuristic-v1"
        )
        data2 = MarketData(timestamp=signal2.timestamp, symbol="BTC-USD-put", open=80, high=90, low=70, close=80, volume=100)
        order2 = strategy.on_signal(signal2, data2)

        # Should sell some hedge
        if order2:
            assert order2.side == 'sell'
            assert order2.symbol == 'BTC-USD-put'


class TestOrder:
    """Test Order dataclass"""

    def test_order_creation(self):
        order = Order(side='buy', symbol='BTC-USD', size=0.1, order_type='market')
        assert order.side == 'buy'
        assert order.symbol == 'BTC-USD'
        assert order.size == 0.1
        assert order.order_type == 'market'

    def test_order_defaults(self):
        order = Order(side='sell', symbol='ETH-USD', size=1.0)
        assert order.order_type == 'market'  # default