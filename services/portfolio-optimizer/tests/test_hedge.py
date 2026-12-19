"""Tests for HedgeOptimizer."""

import math
import numpy as np
import pytest


def test_hedge_cost_bps_scales_with_portfolio_value():
    """cost_bps should equal dollar_cost / portfolio_value * 1e4."""
    from portfolio_optimizer.hedge import HedgeOptimizer

    opt = HedgeOptimizer(risk_free_rate=0.04, implied_vol=0.6, skew=0.05)
    pv1 = 10_000_000.0
    pv2 = 20_000_000.0

    # With same beta and break_prob, doubling portfolio_value doubles target_notional
    # and doubles dollar_cost, so cost_bps (dollar_cost / portfolio_value * 1e4) stays identical.
    h1 = opt.compute_hedge(
        portfolio_value=pv1,
        portfolio_beta=0.8,
        break_prob_1y=0.10,
        max_hedge_cost_bps=500,
    )
    h2 = opt.compute_hedge(
        portfolio_value=pv2,
        portfolio_beta=0.8,
        break_prob_1y=0.10,
        max_hedge_cost_bps=500,
    )
    assert math.isclose(h1.cost_bps, h2.cost_bps, rel_tol=1e-9)
    assert math.isclose(h2.notional, 2.0 * h1.notional, rel_tol=1e-9)

    # Also verify cost_bps = dollar_cost / portfolio_value * 1e4 directly
    # Using digital_option price if selected, or checking details["dollar_cost"]
    assert "dollar_cost" in h1.details
    assert math.isclose(h1.cost_bps, h1.details["dollar_cost"] / pv1 * 1e4, rel_tol=1e-9)


def test_hedge_zero_or_negative_beta_returns_zero_hedge_no_nan():
    """portfolio_beta <= 0 should return zero hedge with no NaN."""
    from portfolio_optimizer.hedge import HedgeOptimizer

    opt = HedgeOptimizer()
    for beta in [0.0, -0.5]:
        h = opt.compute_hedge(
            portfolio_value=10_000_000.0,
            portfolio_beta=beta,
            break_prob_1y=0.15,
            max_hedge_cost_bps=200,
        )
        assert h.notional == 0.0
        assert h.cost_bps == 0.0
        assert not math.isnan(h.notional)
        assert not math.isnan(h.cost_bps)


def test_digital_option_price_honors_break_prob_1y():
    """Digital price should equal exp(-r*T) * (1 - (1 - break_prob_1y)**T)."""
    from portfolio_optimizer.hedge import HedgeOptimizer

    r = 0.04
    opt = HedgeOptimizer(risk_free_rate=r)
    T = 2.0
    break_prob_1y = 0.12
    expected_price = math.exp(-r * T) * (1.0 - (1.0 - break_prob_1y) ** T)

    inst = opt._price_digital_option(
        notional=1_000_000.0,
        expiry=T,
        portfolio_value=10_000_000.0,
        break_prob_1y=break_prob_1y,
    )
    assert math.isclose(inst.details["digital_price"], expected_price, rel_tol=1e-9)


def test_hedge_scales_down_when_over_budget():
    """When nothing fits max_hedge_cost_bps, notional is scaled down to fit and over_budget=False."""
    from portfolio_optimizer.hedge import HedgeOptimizer

    opt = HedgeOptimizer()
    h = opt.compute_hedge(
        portfolio_value=10_000_000.0,
        portfolio_beta=2.0,
        break_prob_1y=0.30,
        max_hedge_cost_bps=5.0,  # Very tight budget
    )
    assert h.cost_bps <= 5.0 + 1e-9
    assert h.notional > 0.0
    assert h.details.get("over_budget") is False
    assert h.details.get("scaled_down") is True


def test_put_spread_notional_is_target_over_width():
    """Put-spread notional should be target_notional / (k1 - k2)."""
    from portfolio_optimizer.hedge import HedgeOptimizer

    opt = HedgeOptimizer()
    target_notional = 1_000_000.0
    inst = opt._price_put_spread(
        target_notional=target_notional,
        expiry=1.0,
        portfolio_value=10_000_000.0,
    )
    k1, k2 = inst.strikes
    expected_notional = target_notional / (k1 - k2)
    assert math.isclose(inst.notional, expected_notional, rel_tol=1e-9)
