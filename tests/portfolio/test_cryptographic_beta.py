"""Tests for cryptographic beta estimation."""

import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest


def test_cryptographic_beta_estimation():
    """Test cryptographic beta estimation using downside exposure convention: beta = -cov(r, dp) / var(dp)."""
    from portfolio_optimizer.risk_model import CryptographicBetaEstimator

    estimator = CryptographicBetaEstimator(window_days=90)

    fixture_path = Path(__file__).resolve().parents[1] / "contracts" / "beta_fixture.json"
    with open(fixture_path) as f:
        fixture = json.load(f)

    dates = pd.to_datetime(fixture["dates"])
    returns_df = pd.DataFrame(fixture["returns"], index=dates)
    signals_df = pd.DataFrame({
        "timestamp": dates,
        "break_prob_1y": fixture["break_prob_1y"],
    })

    betas = estimator.estimate(returns_df, signals_df)

    assert "BTC" in betas.index
    assert "ETH" in betas.index
    assert "QRL" in betas.index
    assert "USDC" in betas.index

    assert betas["BTC"] == pytest.approx(0.5, abs=0.1)
    assert betas["QRL"] == pytest.approx(-0.4, abs=0.1)
    assert abs(betas["USDC"]) < 0.05


def test_cryptographic_beta_estimation_with_nan_handling():
    """Test that NaN values in returns or signals are handled properly."""
    from portfolio_optimizer.risk_model import CryptographicBetaEstimator

    estimator = CryptographicBetaEstimator(window_days=90)
    
    np.random.seed(42)
    n_days = 150
    dates = pd.date_range('2024-01-01', periods=n_days, freq='D')
    
    break_prob = 0.05 + np.random.normal(0, 0.005, n_days)
    break_prob = np.clip(break_prob, 0.001, 0.5)
    
    returns_df = pd.DataFrame({
        'BTC': np.random.normal(0, 0.01, n_days),
        'ETH': np.random.normal(0, 0.015, n_days),
    }, index=dates)
    
    # Introduce some NaN values
    returns_df.loc[dates[10:15], 'BTC'] = np.nan
    returns_df.loc[dates[20:25], 'ETH'] = np.nan
    
    signals_df = pd.DataFrame({
        'timestamp': dates,
        'break_prob_1y': break_prob,
    })
    
    betas = estimator.estimate(returns_df, signals_df)
    
    # Should still produce estimates for both assets
    assert 'BTC' in betas.index
    assert 'ETH' in betas.index
    assert not np.isnan(betas['BTC'])
    assert not np.isnan(betas['ETH'])


def test_factor_covariance_matrix():
    """Test factor covariance matrix construction."""
    from portfolio_optimizer.risk_model import CryptographicRiskModel

    model = CryptographicRiskModel(lookback_days=90)
    
    np.random.seed(42)
    n_days = 200
    dates = pd.date_range('2024-01-01', periods=n_days, freq='D')
    
    returns_df = pd.DataFrame({
        'BTC': np.random.normal(0.0005, 0.02, n_days),
        'ETH': np.random.normal(0.0004, 0.025, n_days),
        'QRL': np.random.normal(0.0006, 0.03, n_days),
    }, index=dates)
    
    betas = pd.Series({'BTC': 1.2, 'ETH': 0.8, 'QRL': -0.5})
    
    factor_cov = model.get_factor_covariance(returns_df, betas)
    
    assert factor_cov.shape == (3, 3)
    assert list(factor_cov.index) == ['BTC', 'ETH', 'QRL']
    assert list(factor_cov.columns) == ['BTC', 'ETH', 'QRL']
    
    # Should be symmetric
    assert np.allclose(factor_cov.values, factor_cov.values.T)
    
    # Diagonal should be positive (variances)
    assert np.all(np.diag(factor_cov.values) > 0)