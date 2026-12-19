"""Tests for portfolio optimizer - CVaR optimization with cryptographic beta constraints."""

import numpy as np
import pytest


def test_cvar_optimization_with_cryptographic_beta():
    """Test CVaR optimization with cryptographic beta constraint."""
    from portfolio_optimizer.optimizer import CVaROptimizer

    optimizer = CVaROptimizer(confidence_level=0.95)

    # Assets: BTC, ETH, QRL, USD
    np.random.seed(42)
    n_assets = 4
    n_periods = 1000
    
    # Generate correlated returns
    mean_returns = np.array([0.15, 0.12, 0.20, 0.02])  # annualized
    cov_matrix = np.array([
        [0.04, 0.02, 0.01, 0.0],
        [0.02, 0.05, 0.005, 0.0],
        [0.01, 0.005, 0.06, 0.0],
        [0.0, 0.0, 0.0, 0.0001],
    ])
    
    returns = np.random.multivariate_normal(mean_returns / 252, cov_matrix / 252, n_periods)
    returns_df = returns  # Keep as numpy array for the optimizer
    
    # Cryptographic betas: BTC high positive, ETH moderate, QRL negative (PQC hedge), USD zero
    cryptographic_betas = np.array([1.2, 0.8, -0.5, 0.0])
    
    weights = optimizer.optimize(
        expected_returns=returns_df.mean(axis=0) * 252,  # annualize
        covariance=cov_matrix,
        cryptographic_betas=cryptographic_betas,
        max_crypto_beta=0.3,
        max_weight=0.5,
    )
    
    # Portfolio cryptographic beta should be constrained
    portfolio_beta = np.dot(weights, cryptographic_betas)
    assert portfolio_beta <= 0.3 + 1e-6, f"Portfolio beta {portfolio_beta} exceeds max 0.3"
    assert np.isclose(weights.sum(), 1.0), f"Weights sum to {weights.sum()}, not 1.0"
    assert np.all(weights >= -1e-6), "Weights should be non-negative"
    assert np.all(weights <= 0.5 + 1e-6), "Weights should respect max_weight"


def test_hedge_ratio_computation():
    """Test hedge ratio computation with cost constraint."""
    from portfolio_optimizer.hedge import HedgeOptimizer, HedgeRecommendation

    optimizer = HedgeOptimizer()
    hedge = optimizer.compute_hedge(
        portfolio_value=10_000_000,
        portfolio_beta=1.2,
        break_prob_1y=0.15,
        max_hedge_cost_bps=200,
    )
    
    assert isinstance(hedge, HedgeRecommendation)
    assert hedge.notional > 0
    assert hedge.cost_bps <= 200
    assert hedge.instrument in ["put_spread", "variance_swap", "digital_option"]
    assert hedge.expiry > 0
    assert len(hedge.strikes) > 0


def test_cvar_optimization_minimum_return_constraint():
    """Test that minimum return constraint is respected."""
    from portfolio_optimizer.optimizer import CVaROptimizer

    optimizer = CVaROptimizer(confidence_level=0.95)
    
    np.random.seed(42)
    mean_returns = np.array([0.10, 0.08, 0.05])
    cov_matrix = np.eye(3) * 0.04
    returns = np.random.multivariate_normal(mean_returns / 252, cov_matrix / 252, 500)
    cryptographic_betas = np.array([0.5, 0.3, 0.1])
    
    weights = optimizer.optimize(
        expected_returns=mean_returns,
        covariance=cov_matrix,
        cryptographic_betas=cryptographic_betas,
        max_crypto_beta=1.0,  # Not binding
        max_weight=1.0,
        min_expected_return=0.08,  # Binding constraint
    )
    
    portfolio_return = np.dot(weights, mean_returns)
    assert portfolio_return >= 0.08 - 1e-4, f"Portfolio return {portfolio_return} below minimum 0.08"


def test_cvar_optimization_no_feasible_solution():
    """Test handling of infeasible constraints."""
    from portfolio_optimizer.optimizer import CVaROptimizer, InfeasibleOptimizationError

    optimizer = CVaROptimizer(confidence_level=0.95)
    
    mean_returns = np.array([0.05, 0.03])
    cov_matrix = np.eye(2) * 0.04
    cryptographic_betas = np.array([1.0, 1.0])
    
    with pytest.raises(InfeasibleOptimizationError):
        optimizer.optimize(
            expected_returns=mean_returns,
            covariance=cov_matrix,
            cryptographic_betas=cryptographic_betas,
            max_crypto_beta=0.1,  # Too restrictive
            max_weight=0.5,
            min_expected_return=0.20,  # Too high
        )


def test_cvar_default_solver_is_clarabel():
    """Default solver should be CLARABEL."""
    from portfolio_optimizer.optimizer import CVaROptimizer

    opt = CVaROptimizer()
    assert opt.solver == "CLARABEL"


def test_cvar_accepts_python_list_inputs():
    """CVaROptimizer.optimize should accept plain Python lists."""
    from portfolio_optimizer.optimizer import CVaROptimizer

    opt = CVaROptimizer(n_scenarios=500)
    expected_returns = [0.12, 0.08, 0.02]
    covariance = [
        [0.04, 0.01, 0.0],
        [0.01, 0.03, 0.0],
        [0.0, 0.0, 0.0001],
    ]
    cryptographic_betas = [0.8, 0.3, 0.0]

    weights = opt.optimize(
        expected_returns=expected_returns,
        covariance=covariance,
        cryptographic_betas=cryptographic_betas,
        max_crypto_beta=0.5,
        max_weight=1.0,
        min_expected_return=0.05,
    )
    assert np.isclose(weights.sum(), 1.0, atol=1e-5)
    assert np.dot(weights, cryptographic_betas) <= 0.5 + 1e-6


def test_cvar_max_crypto_beta_zero_respected():
    """max_crypto_beta=0.0 should not be overwritten by default."""
    from portfolio_optimizer.optimizer import CVaROptimizer

    opt = CVaROptimizer(n_scenarios=500)
    expected_returns = [0.15, 0.10]
    covariance = [[0.04, 0.0], [0.0, 0.04]]
    cryptographic_betas = [0.8, -0.4]

    weights = opt.optimize(
        expected_returns=expected_returns,
        covariance=covariance,
        cryptographic_betas=cryptographic_betas,
        max_crypto_beta=0.0,
        max_weight=1.0,
        min_expected_return=0.05,
    )
    assert np.dot(weights, cryptographic_betas) <= 1e-6


def test_cvar_btc_qrl_beta_constraint():
    """With BTC beta=0.8 and QRL beta=-0.4, max_crypto_beta=0.3 forces w @ beta <= 0.3 + 1e-6."""
    from portfolio_optimizer.optimizer import CVaROptimizer

    opt = CVaROptimizer(n_scenarios=1000)
    expected_returns = [0.20, 0.10]
    covariance = [[0.05, 0.01], [0.01, 0.05]]
    cryptographic_betas = [0.8, -0.4]

    weights = opt.optimize(
        expected_returns=expected_returns,
        covariance=covariance,
        cryptographic_betas=cryptographic_betas,
        max_crypto_beta=0.3,
        max_weight=1.0,
        min_expected_return=0.05,
    )
    assert np.dot(weights, cryptographic_betas) <= 0.3 + 1e-6


def test_cvar_supplied_scenarios_changes_result():
    """Supplied scenarios matrix should be used instead of Gaussian generation."""
    from portfolio_optimizer.optimizer import CVaROptimizer

    opt = CVaROptimizer(n_scenarios=500)
    expected_returns = [0.15, 0.10]
    covariance = [[0.04, 0.0], [0.0, 0.04]]
    cryptographic_betas = [0.5, 0.1]

    w_gaussian = opt.optimize(
        expected_returns=expected_returns,
        covariance=covariance,
        cryptographic_betas=cryptographic_betas,
        max_crypto_beta=0.5,
        max_weight=1.0,
        min_expected_return=0.05,
    )

    # Supply scenarios where asset 0 has heavy left-tail losses
    rng = np.random.default_rng(123)
    scenarios = rng.normal(0.001, 0.005, size=(500, 2))
    scenarios[:50, 0] = -0.25  # Severe crash in asset 0

    w_custom = opt.optimize(
        expected_returns=expected_returns,
        covariance=covariance,
        cryptographic_betas=cryptographic_betas,
        max_crypto_beta=0.5,
        max_weight=1.0,
        min_expected_return=0.05,
        scenarios=scenarios,
    )

    assert not np.allclose(w_gaussian, w_custom, atol=1e-2)


def test_cvar_does_not_mutate_global_numpy_rng():
    """CVaROptimizer should use local default_rng and leave global np.random untouched."""
    from portfolio_optimizer.optimizer import CVaROptimizer

    np.random.seed(999)
    state_before = np.random.get_state()

    opt = CVaROptimizer(n_scenarios=200)
    opt.optimize(
        expected_returns=[0.10, 0.08],
        covariance=[[0.04, 0.0], [0.0, 0.04]],
        cryptographic_betas=[0.5, 0.2],
        max_crypto_beta=0.5,
        max_weight=1.0,
        min_expected_return=0.05,
    )

    state_after = np.random.get_state()
    assert state_before[0] == state_after[0]
    assert np.array_equal(state_before[1], state_after[1])
    assert state_before[2:] == state_after[2:]
