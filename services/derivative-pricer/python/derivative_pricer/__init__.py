"""
Python wrapper for derivative pricer.

This module provides a Pythonic interface to the Rust-based derivative pricing engine.
"""

from typing import Literal, Tuple
import numpy as np

# Import the Rust extension module
try:
    from derivative_pricer._native import (
        price_digital_break_option as _price_digital_break_option,
        price_cat_bond as _price_cat_bond,
        price_variance_swap as _price_variance_swap,
        greeks_digital_break_option as _greeks_digital_break_option,
        greeks_cat_bond as _greeks_cat_bond,
        migration_forward as _migration_forward,
        scenario_shock as _scenario_shock,
        CIR, OU, GBM,
    )
except ImportError:
    # For development without compiled extension
    _price_digital_break_option = None
    _price_cat_bond = None
    _price_variance_swap = None
    _greeks_digital_break_option = None
    _greeks_cat_bond = None
    _migration_forward = None
    _scenario_shock = None
    CIR = OU = GBM = None


BreakProbProcess = Literal["CIR", "OU", "GBM"]


# Re-export process constants
__all__ = [
    "price_digital_break_option",
    "price_cat_bond",
    "price_variance_swap",
    "greeks_digital_break_option",
    "greeks_cat_bond",
    "price_digital_break_option_batch",
    "price_cat_bond_batch",
    "migration_forward",
    "scenario_shock",
    "BreakProbProcess",
    "CIR", "OU", "GBM",
]


def price_digital_break_option(
    notional: float,
    expiry: float,
    break_prob_1y: float,
    risk_free_rate: float,
    n_paths: int = 100_000,
) -> float:
    """
    Price a digital (binary) option on cryptographic break event.
    
    Pays `notional` if a break occurs before expiry, 0 otherwise.
    
    Args:
        notional: Payoff amount if break occurs
        expiry: Time to expiry in years
        break_prob_1y: 1-year probability of ECDLP break
        risk_free_rate: Risk-free interest rate
        n_paths: Number of Monte Carlo paths
        
    Returns:
        Option price (present value)
    """
    if _price_digital_break_option is None:
        raise RuntimeError("Rust extension not compiled. Run 'maturin develop' first.")
    
    return _price_digital_break_option(
        notional, expiry, break_prob_1y, risk_free_rate, n_paths
    )


def price_cat_bond(
    principal: float,
    coupon: float,
    maturity: float,
    break_prob_1y: float,
    recovery_rate: float,
    risk_free_rate: float,
) -> float:
    """
    Price a catastrophe bond linked to cryptographic break risk.
    
    Pays coupon annually if no break occurs.
    At maturity, pays principal if no break, recovery_rate * principal if break occurred.
    
    Args:
        principal: Face value of bond
        coupon: Annual coupon rate
        maturity: Time to maturity in years
        break_prob_1y: Annual break probability
        recovery_rate: Recovery rate on break (0-1)
        risk_free_rate: Risk-free interest rate
        
    Returns:
        Bond price (present value)
    """
    if _price_cat_bond is None:
        raise RuntimeError("Rust extension not compiled. Run 'maturin develop' first.")
    
    return _price_cat_bond(
        principal, coupon, maturity, break_prob_1y, recovery_rate, risk_free_rate
    )


def price_variance_swap(
    strike: float,
    notional: float,
    maturity: float,
    break_prob_process: BreakProbProcess = "CIR",
    kappa: float = 2.0,
    theta: float = 0.1,
    sigma: float = 0.3,
    n_paths: int = 50_000,
    risk_free_rate: float = 0.05,
    initial_value: float | None = None,
) -> float:
    """
    Price a variance swap on break probability process.
    
    Payoff = notional * (realized_variance - strike)
    
    Args:
        strike: Variance strike (annualized variance)
        notional: Vega notional
        maturity: Time to maturity in years
        break_prob_process: Process for break probability ("CIR", "OU", "GBM")
        kappa: Mean reversion speed
        theta: Long-term mean
        sigma: Volatility of volatility
        n_paths: Number of Monte Carlo paths
        
    Returns:
        Variance swap price (present value)
    """
    if _price_variance_swap is None:
        raise RuntimeError("Rust extension not compiled. Run 'maturin develop' first.")
    
    return _price_variance_swap(
        strike,
        notional,
        maturity,
        break_prob_process,
        kappa,
        theta,
        sigma,
        n_paths,
        risk_free_rate,
        initial_value,
    )


def migration_forward(
    spot_ratio: float,
    r_pqc: float,
    r_btc: float,
    t: float,
) -> float:
    """Compute covered interest parity forward for PQC/BTC migration ratio."""
    if _migration_forward is None:
        raise RuntimeError("Rust extension not compiled. Run 'maturin develop' first.")
    return _migration_forward(spot_ratio, r_pqc, r_btc, t)


def scenario_shock(
    principal: float,
    coupon: float,
    maturity: float,
    break_prob_1y: float,
    recovery_rate: float,
    risk_free_rate: float,
    break_prob_shock: float = 0.0,
    rate_shock: float = 0.0,
) -> dict[str, float]:
    """Run a scenario shock on a catastrophe bond."""
    if _scenario_shock is None:
        raise RuntimeError("Rust extension not compiled. Run 'maturin develop' first.")
    return _scenario_shock(
        principal,
        coupon,
        maturity,
        break_prob_1y,
        recovery_rate,
        risk_free_rate,
        break_prob_shock,
        rate_shock,
    )


def greeks_digital_break_option(
    notional: float,
    expiry: float,
    break_prob_1y: float,
    risk_free_rate: float,
    n_paths: int = 20_000,
    bump_size: float = 0.001,
) -> dict:
    """
    Compute greeks for digital break option.
    
    Returns:
        dict with keys: delta, theta, rho, vega
    """
    if _greeks_digital_break_option is None:
        raise RuntimeError("Rust extension not compiled. Run 'maturin develop' first.")
    
    return _greeks_digital_break_option(
        notional, expiry, break_prob_1y, risk_free_rate, n_paths, bump_size
    )


def greeks_cat_bond(
    principal: float,
    coupon: float,
    maturity: float,
    break_prob_1y: float,
    recovery_rate: float,
    risk_free_rate: float,
) -> dict:
    """
    Compute greeks for catastrophe bond.
    
    Returns:
        dict with keys: dv01, break_beta, duration, convexity
    """
    if _greeks_cat_bond is None:
        raise RuntimeError("Rust extension not compiled. Run 'maturin develop' first.")
    
    return _greeks_cat_bond(
        principal, coupon, maturity, break_prob_1y, recovery_rate, risk_free_rate
    )


# Convenience functions for batch pricing
def price_digital_break_option_batch(
    notional: float,
    expiry: float,
    break_prob_1y: np.ndarray,
    risk_free_rate: float,
    n_paths: int = 100_000,
) -> np.ndarray:
    """Price digital break option for array of break probabilities."""
    return np.array([
        price_digital_break_option(notional, expiry, bp, risk_free_rate, n_paths)
        for bp in break_prob_1y
    ])


def price_cat_bond_batch(
    principal: float,
    coupon: float,
    maturity: float,
    break_prob_1y: np.ndarray,
    recovery_rate: float,
    risk_free_rate: float,
) -> np.ndarray:
    """Price catastrophe bond for array of break probabilities."""
    return np.array([
        price_cat_bond(principal, coupon, maturity, bp, recovery_rate, risk_free_rate)
        for bp in break_prob_1y
    ])