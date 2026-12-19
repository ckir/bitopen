"""Tests for Ray sharding, boundary handling, empty shards, and lifecycle."""

from datetime import datetime, timedelta
from unittest.mock import patch
import pytest

from backtest_engine.config import BacktestConfig
from backtest_engine.data import BacktestResult, Signal
from backtest_engine.engine import BacktestEngine
from backtest_engine.ray_runner import DistributedBacktestEngine
from backtest_engine.strategies import EventDrivenMomentumStrategy


def _make_shard_result(
    start: datetime,
    end: datetime,
    initial_cash: float,
    final_value: float,
) -> BacktestResult:
    total_return = (final_value / initial_cash) - 1.0
    return BacktestResult(
        strategy_name="TestStrategy",
        start_date=start,
        end_date=end,
        initial_cash=initial_cash,
        final_value=final_value,
        total_return=total_return,
        annualized_return=total_return,
        sharpe=1.0,
        sortino=1.0,
        max_drawdown=0.0,
        calmar=0.0,
        volatility=0.1,
        trades=[],
        equity_curve=[(start, initial_cash), (end, final_value)],
        metrics={},
    )


def test_two_shards_at_10_pct_aggregate_to_21_pct():
    """Two shards at +10% each aggregate to +21% compounded return."""
    engine = DistributedBacktestEngine()
    s1 = _make_shard_result(datetime(2026, 1, 1), datetime(2026, 6, 30), 1_000_000.0, 1_100_000.0)
    s2 = _make_shard_result(datetime(2026, 7, 1), datetime(2026, 12, 31), 1_000_000.0, 1_100_000.0)

    agg = engine._aggregate_results([s1, s2])
    assert agg.total_return == pytest.approx(0.21)
    assert agg.final_value == pytest.approx(1_210_000.0)


def test_boundary_signal_executes_once_half_open():
    """A signal at shard boundary executes in [start, end) of second shard only, not first."""
    config = BacktestConfig(initial_cash=1_000_000.0)
    boundary = datetime(2026, 6, 15, 0, 0)
    engine = BacktestEngine(config)

    # Inject a single signal right at the boundary
    boundary_signal = Signal(
        signal_id="boundary-1",
        timestamp=boundary,
        curve="secp256k1",
        break_prob_1y=0.9,
        break_prob_5y=0.9,
        expected_constant=1.0,
        confidence=0.9,
        evidence_ids=["ev-1"],
        model_version="v1",
    )
    engine.data_provider.signals.signals = [boundary_signal]

    strat1 = EventDrivenMomentumStrategy(entry_threshold=0.3, exit_threshold=0.1, position_size=0.1)
    res1 = engine.run(strat1, datetime(2026, 1, 1), boundary, end_inclusive=False)

    strat2 = EventDrivenMomentumStrategy(entry_threshold=0.3, exit_threshold=0.1, position_size=0.1)
    res2 = engine.run(strat2, boundary, datetime(2026, 12, 31), end_inclusive=False)

    assert len(res1.trades) == 0
    assert len(res2.trades) == 1


def test_empty_shard_yields_flat_result_instead_of_value_error():
    """A shard with no signals yields a flat BacktestResult instead of raising ValueError."""
    config = BacktestConfig(initial_cash=1_000_000.0)
    engine = BacktestEngine(config)
    engine.data_provider.signals.signals = []

    strat = EventDrivenMomentumStrategy(entry_threshold=0.3, exit_threshold=0.1, position_size=0.1)
    res = engine.run(strat, datetime(2026, 1, 1), datetime(2026, 1, 10))

    assert res.final_value == pytest.approx(1_000_000.0)
    assert res.total_return == pytest.approx(0.0)
    assert res.trades == []


def test_distributed_engine_owns_ray_init_shutdown():
    """DistributedBacktestEngine owns Ray init/shutdown rather than run_distributed_backtest."""
    dist_engine = DistributedBacktestEngine()

    with patch("backtest_engine.ray_runner.ray") as mock_ray:
        mock_ray.is_initialized.side_effect = [False, True]
        mock_ray.get.return_value = [
            _make_shard_result(datetime(2026, 1, 1), datetime(2026, 1, 10), 1_000_000.0, 1_000_000.0)
        ]
        dist_engine.run_strategy_comparison(
            strategies=[{"class": "EventDrivenMomentumStrategy", "params": {}}],
            start=datetime(2026, 1, 1),
            end=datetime(2026, 1, 10),
            n_shards=1,
        )
        # DistributedBacktestEngine initialized Ray once and did NOT shut it down mid-session
        assert mock_ray.init.call_count == 1
        assert mock_ray.shutdown.call_count == 0

        dist_engine.shutdown()
        assert mock_ray.shutdown.call_count == 1
