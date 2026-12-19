"""Tests for backtest metrics computation."""

from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import pytest

from backtest_engine.data import Fill, Order, OrderSide, OrderType
from backtest_engine.metrics import compute_metrics


def test_equity_curve_resampled_to_daily_and_sharpe_sortino():
    """Equity curve is resampled to daily bars; Sharpe & Sortino use excess returns over r_f/252."""
    # Sub-daily points across 5 days
    timestamps = [
        datetime(2026, 1, 1, 9, 0),
        datetime(2026, 1, 1, 16, 0),
        datetime(2026, 1, 2, 16, 0),
        datetime(2026, 1, 3, 16, 0),
        datetime(2026, 1, 4, 16, 0),
        datetime(2026, 1, 5, 16, 0),
    ]
    values = [100.0, 100.0, 102.0, 101.0, 104.0, 103.0]
    eq = pd.Series(values, index=pd.DatetimeIndex(timestamps))

    rf = 0.04
    metrics = compute_metrics(eq, trades=[], risk_free_rate=rf)

    daily = eq.resample("1D").last().dropna()
    daily_returns = daily.pct_change().dropna()
    excess = daily_returns - rf / 252.0

    expected_sharpe = (excess.mean() / excess.std()) * np.sqrt(252)
    downside_dev = np.sqrt(np.mean(np.minimum(excess.values, 0.0) ** 2))
    expected_sortino = (excess.mean() / downside_dev) * np.sqrt(252)

    assert metrics.sharpe == pytest.approx(expected_sharpe)
    assert metrics.sortino == pytest.approx(expected_sortino)


def test_trade_metrics_from_round_trips_and_profit_factor_none_when_no_losses():
    """Trade metrics are computed from closed round trips; profit_factor is None when no losses."""
    eq = pd.Series(
        [1000.0, 1050.0, 1100.0],
        index=pd.DatetimeIndex([datetime(2026, 1, 1), datetime(2026, 1, 2), datetime(2026, 1, 3)]),
    )
    trades = [
        Fill(
            order=Order(side=OrderSide.BUY, symbol="BTC-USD", size=1.0, order_type=OrderType.MARKET),
            fill_price=100.0,
            fill_size=1.0,
            fill_time=datetime(2026, 1, 1),
            commission=1.0,
        ),
        Fill(
            order=Order(side=OrderSide.SELL, symbol="BTC-USD", size=1.0, order_type=OrderType.MARKET),
            fill_price=110.0,
            fill_size=1.0,
            fill_time=datetime(2026, 1, 2),
            commission=1.0,
        ),
    ]
    metrics = compute_metrics(eq, trades=trades)

    assert metrics.win_rate == pytest.approx(1.0)
    assert metrics.profit_factor is None
    assert metrics.avg_trade_return > 0.0
    assert metrics.max_consecutive_wins == 1
    assert metrics.max_consecutive_losses == 0
