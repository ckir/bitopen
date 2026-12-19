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
    
    # Expected using continuous compounding:
    # lambda = -ln(1 - break_prob_1y)
    # survival = exp(-lambda * T)
    # PV(coupons) = C * P * (1 - exp(-(r+lambda)*T)) / (r+lambda)
    # PV(principal) = P * survival * exp(-r*T)
    lambda_ = -math.log(1.0 - 0.10)
    survival = math.exp(-lambda_ * 3.0)
    discount = math.exp(-0.05 * 3.0)
    pv_coupons = 0.08 * 10_000_000 * (1.0 - math.exp(-(0.05 + lambda_) * 3.0)) / (0.05 + lambda_)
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