"""Tests for Python derivative pricer wrapper."""

import pytest


def test_variance_swap_on_break_prob():
    """Test variance swap pricing on break probability process."""
    from derivative_pricer import price_variance_swap
    
    # Variance swap on break probability process
    strike = 0.04  # 20% annualized vol
    notional = 1_000_000
    maturity = 1.0
    
    price = price_variance_swap(strike, notional, maturity, break_prob_process="CIR")
    
    assert isinstance(price, float)
    assert price > -notional * 0.5  # bounded loss
    assert price < notional * 0.5   # bounded gain


def test_digital_break_option():
    """Test digital break option pricing."""
    from derivative_pricer import price_digital_break_option
    
    price = price_digital_break_option(
        notional=1_000_000,
        expiry=1.0,
        break_prob_1y=0.15,
        risk_free_rate=0.05,
        n_paths=50000,
    )
    
    # Expected: notional * break_prob * exp(-r*T)
    expected = 1_000_000 * 0.15 * (2.718281828 ** (-0.05 * 1.0))
    
    # Within 10% Monte Carlo error
    rel_error = abs(price - expected) / expected
    assert rel_error < 0.10, f"Price {price} vs expected {expected}, rel_error {rel_error}"


def test_catastrophe_bond():
    """Test catastrophe bond pricing."""
    import math
    from derivative_pricer import price_cat_bond
    
    price = price_cat_bond(
        principal=10_000_000,
        coupon=0.08,
        maturity=3.0,
        break_prob_1y=0.10,
        recovery_rate=0.0,
        risk_free_rate=0.05,
    )
    
    # Expected using discrete annual coupons:
    # lambda = -ln(1 - break_prob_1y)
    # survival = exp(-lambda * T)
    # PV(coupons) = sum_{t=1}^3 C * P * exp(-(r+lambda)*t)
    # PV(principal) = P * survival * exp(-r*T)
    lambda_ = -math.log(1.0 - 0.10)
    survival = math.exp(-lambda_ * 3.0)
    discount = math.exp(-0.05 * 3.0)
    pv_coupons = sum(0.08 * 10_000_000 * math.exp(-(0.05 + lambda_) * t) for t in (1, 2, 3))
    pv_principal = 10_000_000 * survival * discount
    expected = pv_coupons + pv_principal
    
    rel_error = abs(price - expected) / expected
    assert rel_error < 0.01, f"Price {price} vs expected {expected}, rel_error {rel_error}"


def test_catastrophe_bond_with_recovery():
    """Test catastrophe bond with recovery rate."""
    from derivative_pricer import price_cat_bond
    
    price_with_recovery = price_cat_bond(
        principal=10_000_000,
        coupon=0.08,
        maturity=2.0,
        break_prob_1y=0.15,
        recovery_rate=0.4,
        risk_free_rate=0.05,
    )
    
    price_no_recovery = price_cat_bond(
        principal=10_000_000,
        coupon=0.08,
        maturity=2.0,
        break_prob_1y=0.15,
        recovery_rate=0.0,
        risk_free_rate=0.05,
    )
    
    assert price_with_recovery > price_no_recovery


def test_greeks_digital_option():
    """Test greeks for digital option."""
    from derivative_pricer import greeks_digital_break_option
    
    greeks = greeks_digital_break_option(
        notional=1_000_000,
        expiry=1.0,
        break_prob_1y=0.15,
        risk_free_rate=0.05,
        n_paths=20000,
    )
    
    assert "delta" in greeks  # sensitivity to break_prob
    assert "theta" in greeks  # sensitivity to time
    assert "rho" in greeks    # sensitivity to interest rate
    assert all(isinstance(v, float) for v in greeks.values())


def test_greeks_cat_bond():
    """Test greeks for catastrophe bond."""
    from derivative_pricer import greeks_cat_bond
    
    greeks = greeks_cat_bond(
        principal=10_000_000,
        coupon=0.08,
        maturity=3.0,
        break_prob_1y=0.10,
        recovery_rate=0.0,
        risk_free_rate=0.05,
    )
    
    assert "dv01" in greeks      # dollar value of 1bp
    assert "break_beta" in greeks  # sensitivity to break prob
    assert "duration" in greeks    # modified duration
    assert all(isinstance(v, float) for v in greeks.values())


def test_wrapper_returns_numeric_greeks():
    """Test that greeks_cat_bond wrapper returns numeric float values (not dict keys)."""
    from derivative_pricer import greeks_cat_bond

    greeks = greeks_cat_bond(
        principal=10_000_000,
        coupon=0.08,
        maturity=3.0,
        break_prob_1y=0.10,
        recovery_rate=0.0,
        risk_free_rate=0.05,
    )

    assert isinstance(greeks, dict)
    assert set(greeks.keys()) == {"dv01", "break_beta", "duration", "convexity"}
    assert all(isinstance(v, float) for v in greeks.values())


def test_invalid_inputs_raise_value_error():
    """Invalid inputs (break_prob_1y=1.0, NaN, inf, n_paths=0) raise ValueError."""
    import math
    from derivative_pricer import price_digital_break_option, price_cat_bond

    with pytest.raises(ValueError):
        price_digital_break_option(1_000_000, 1.0, 1.0, 0.05)
    with pytest.raises(ValueError):
        price_digital_break_option(math.nan, 1.0, 0.1, 0.05)
    with pytest.raises(ValueError):
        price_digital_break_option(1_000_000, math.inf, 0.1, 0.05)
    with pytest.raises(ValueError):
        price_digital_break_option(1_000_000, 1.0, 0.1, 0.05, n_paths=0)
    with pytest.raises(ValueError):
        price_cat_bond(10_000_000, 0.05, 2.0, 1.0, 0.0, 0.05)


def test_cat_bond_zero_coupon_duration_dv01():
    """Zero-coupon, zero-break cat bond has duration ~= T and dv01 ~= P * T * 1e-4."""
    from derivative_pricer import price_cat_bond, greeks_cat_bond

    principal = 10_000_000.0
    maturity = 3.0
    price = price_cat_bond(principal, 0.0, maturity, 0.0, 0.0, 0.05)
    greeks = greeks_cat_bond(principal, 0.0, maturity, 0.0, 0.0, 0.05)

    assert abs(greeks["duration"] - maturity) < 1e-6
    expected_dv01 = price * maturity * 1e-4
    assert abs(greeks["dv01"] - expected_dv01) / expected_dv01 < 1e-5


def test_digital_option_theta_negative():
    """Long digital option has negative theta (time decay)."""
    from derivative_pricer import greeks_digital_break_option

    greeks = greeks_digital_break_option(1_000_000, 2.0, 0.15, 0.05)
    assert greeks["theta"] < 0.0


def test_migration_forward_and_scenario_shock():
    """Test migration_forward and scenario_shock functions."""
    import math
    from derivative_pricer import migration_forward, scenario_shock

    fwd = migration_forward(1.0, 0.08, 0.03, 2.0)
    assert abs(fwd - math.exp((0.08 - 0.03) * 2.0)) < 1e-12

    shocked = scenario_shock(
        principal=10_000_000.0,
        coupon=0.05,
        maturity=3.0,
        break_prob_1y=0.10,
        recovery_rate=0.0,
        risk_free_rate=0.05,
        break_prob_shock=0.10,
        rate_shock=0.02,
    )
    assert shocked["shocked_price"] < shocked["base_price"]
    assert abs(shocked["pnl"] - (shocked["shocked_price"] - shocked["base_price"])) < 1e-6