"""Tests for Portfolio accounting (long, short, cover, mark-to-market, total_value)"""

from datetime import datetime
import pytest

from backtest_engine.data import Fill, Order, OrderSide, OrderType, Portfolio


def test_buy_long_unchanged_price_total_value():
    """Buying $50k BTC at unchanged price leaves total_value(prices) == 1e6 - costs."""
    portfolio = Portfolio(initial_cash=1_000_000.0, cash=1_000_000.0)
    fill = Fill(
        order=Order(side=OrderSide.BUY, symbol="BTC-USD", size=1.0, order_type=OrderType.MARKET),
        fill_price=50_000.0,
        fill_size=1.0,
        fill_time=datetime(2026, 1, 1, 12, 0),
        commission=50.0,
        slippage=0.0,
    )
    portfolio.update(fill)
    prices = {"BTC-USD": 50_000.0}
    portfolio.mark_to_market(prices)

    assert portfolio.total_value(prices) == pytest.approx(1_000_000.0 - 50.0)
    assert portfolio.positions["BTC-USD"].size == pytest.approx(1.0)
    assert portfolio.positions["BTC-USD"].unrealized_pnl == pytest.approx(0.0)


def test_short_then_cover_same_price_no_frozen_unrealized_pnl():
    """Shorting then covering at same price ends at 1e6 - costs with no frozen unrealized_pnl."""
    portfolio = Portfolio(initial_cash=1_000_000.0, cash=1_000_000.0)
    short_fill = Fill(
        order=Order(side=OrderSide.SELL, symbol="BTC-USD", size=1.0, order_type=OrderType.MARKET),
        fill_price=50_000.0,
        fill_size=1.0,
        fill_time=datetime(2026, 1, 1, 12, 0),
        commission=50.0,
    )
    portfolio.update(short_fill)
    portfolio.mark_to_market({"BTC-USD": 55_000.0})
    assert portfolio.positions["BTC-USD"].unrealized_pnl == pytest.approx(-5_000.0)

    cover_fill = Fill(
        order=Order(side=OrderSide.BUY, symbol="BTC-USD", size=1.0, order_type=OrderType.MARKET),
        fill_price=50_000.0,
        fill_size=1.0,
        fill_time=datetime(2026, 1, 2, 12, 0),
        commission=50.0,
    )
    portfolio.update(cover_fill)
    prices = {"BTC-USD": 50_000.0}
    portfolio.mark_to_market(prices)

    assert portfolio.positions["BTC-USD"].size == pytest.approx(0.0)
    assert portfolio.positions["BTC-USD"].unrealized_pnl == pytest.approx(0.0)
    assert portfolio.total_value(prices) == pytest.approx(1_000_000.0 - 100.0)


def test_short_cover_pnl_is_realized():
    """Shorting at 50k and covering at 45k realizes +5k PnL."""
    portfolio = Portfolio(initial_cash=1_000_000.0, cash=1_000_000.0)
    short_fill = Fill(
        order=Order(side=OrderSide.SELL, symbol="BTC-USD", size=1.0, order_type=OrderType.MARKET),
        fill_price=50_000.0,
        fill_size=1.0,
        fill_time=datetime(2026, 1, 1, 12, 0),
        commission=50.0,
    )
    portfolio.update(short_fill)

    cover_fill = Fill(
        order=Order(side=OrderSide.BUY, symbol="BTC-USD", size=1.0, order_type=OrderType.MARKET),
        fill_price=45_000.0,
        fill_size=1.0,
        fill_time=datetime(2026, 1, 2, 12, 0),
        commission=45.0,
    )
    portfolio.update(cover_fill)
    prices = {"BTC-USD": 45_000.0}
    portfolio.mark_to_market(prices)

    assert portfolio.positions["BTC-USD"].realized_pnl == pytest.approx(5_000.0)
    assert portfolio.positions["BTC-USD"].unrealized_pnl == pytest.approx(0.0)
    assert portfolio.total_value(prices) == pytest.approx(1_000_000.0 + 5_000.0 - 95.0)
