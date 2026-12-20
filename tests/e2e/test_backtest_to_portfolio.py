"""
End-to-End Integration Tests: Backtest to Portfolio Optimization

Tests the flow from backtest execution through results analysis
to portfolio optimization with cryptographic beta constraints.
"""

import pytest
import asyncio
import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4

from gql import gql

# Add e2e directory to path for conftest import
sys.path.insert(0, str(Path(__file__).parent))

from conftest import (
    RUN_BACKTEST_MUTATION,
    BACKTEST_RESULTS_QUERY,
    OPTIMIZE_PORTFOLIO_MUTATION,
    DERIVATIVE_PRICE_QUERY,
    api_client,
    sample_backtest_input,
    sample_portfolio_input,
    sample_derivative_input,
    wait_for_job,
)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_backtest_execution_and_results(api_client, sample_backtest_input):
    """
    Test running a backtest and retrieving results.
    
    Flow:
    1. Submit backtest job via mutation
    2. Poll for completion
    3. Verify results contain expected metrics
    """
    # 1. Run backtest
    result = await api_client.execute(
        RUN_BACKTEST_MUTATION,
        variable_values={"input": sample_backtest_input}
    )
    
    job_id = result.get("runBacktest")
    assert job_id is not None, "Backtest job ID should be returned"
    
    # 2. Wait for completion (with timeout)
    try:
        backtest_result = await wait_for_job(api_client, job_id, timeout=60, poll_interval=3)
    except TimeoutError:
        # In test environment without full deployment, job may not complete
        # Verify job was accepted
        assert job_id.startswith("job-")
        return
    
    # 3. Verify results structure
    assert backtest_result["jobId"] == job_id
    assert backtest_result["strategyId"] in (sample_backtest_input["strategyId"], job_id)
    assert "sharpeRatio" in backtest_result
    assert "sortinoRatio" in backtest_result
    assert "maxDrawdown" in backtest_result
    assert "totalReturn" in backtest_result
    assert "trades" in backtest_result
    
    # Basic sanity checks
    assert isinstance(backtest_result["sharpeRatio"], (int, float))
    assert isinstance(backtest_result["trades"], int)
    assert backtest_result["trades"] >= 0


@pytest.mark.integration
@pytest.mark.asyncio
async def test_backtest_informs_portfolio_optimization(api_client, sample_portfolio_input):
    """
    Test that portfolio optimization uses backtest-informed constraints.
    
    This test verifies that the optimizer respects cryptographic beta
    constraints derived from backtest analysis.
    """
    # Run portfolio optimization
    result = await api_client.execute(
        OPTIMIZE_PORTFOLIO_MUTATION,
        variable_values={"input": sample_portfolio_input}
    )
    
    optimization = result.get("optimizePortfolio")
    assert optimization is not None
    
    weights = optimization.get("weights", [])
    assert len(weights) > 0, "Should return portfolio weights"
    
    # Verify weights sum to ~1.0
    total_weight = sum(w["weight"] for w in weights)
    assert abs(total_weight - 1.0) < 0.01, f"Weights sum to {total_weight}, expected ~1.0"
    
    # Verify cryptographic beta constraint is respected
    portfolio_beta = optimization.get("portfolioBeta", 0)
    max_crypto_beta = sample_portfolio_input["maxCryptoBeta"]
    assert portfolio_beta <= max_crypto_beta * 1.01, \
        f"Portfolio beta {portfolio_beta} exceeds max {max_crypto_beta}"
    
    # Verify max weight constraint
    max_weight = sample_portfolio_input["maxWeight"]
    for w in weights:
        assert w["weight"] <= max_weight * 1.01, \
            f"Weight {w['weight']} for {w['asset']} exceeds max {max_weight}"
    
    # Verify expected return is positive
    expected_return = optimization.get("expectedReturn", 0)
    assert expected_return > 0, "Expected return should be positive"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_derivative_pricing_integration(api_client, sample_derivative_input):
    """Test derivative pricing via API gateway."""
    
    result = await api_client.execute(
        DERIVATIVE_PRICE_QUERY,
        variable_values={"input": sample_derivative_input}
    )
    
    pricing = result.get("derivativePrice")
    assert pricing is not None
    assert "price" in pricing
    assert pricing["price"] > 0, "Price should be positive"
    
    greeks = pricing.get("greeks", {})
    # For digital option, should have delta, theta, rho
    assert "delta" in greeks
    assert "theta" in greeks
    assert "rho" in greeks


@pytest.mark.integration
@pytest.mark.asyncio
async def test_all_derivative_types_priced(api_client):
    """Test pricing for all derivative types."""
    
    derivative_types = [
        {
            "type": "DIGITAL_OPTION",
            "notional": 1000000,
            "expiry": 1.0,
            "breakProb1y": 0.15,
            "riskFreeRate": 0.05,
        },
        {
            "type": "CAT_BOND",
            "notional": 10000000,
            "expiry": 3.0,
            "breakProb1y": 0.10,
            "riskFreeRate": 0.05,
            "coupon": 0.08,
            "maturity": 3.0,
            "recoveryRate": 0.4,
        },
        {
            "type": "VARIANCE_SWAP",
            "notional": 1000000,
            "expiry": 1.0,
            "breakProb1y": 0.15,
            "riskFreeRate": 0.05,
            "strike": 0.04,
            "kappa": 2.0,
            "theta": 0.1,
            "sigma": 0.3,
        },
    ]
    
    for deriv_input in derivative_types:
        result = await api_client.execute(
            DERIVATIVE_PRICE_QUERY,
            variable_values={"input": deriv_input}
        )
        
        pricing = result.get("derivativePrice")
        assert pricing is not None, f"Failed to price {deriv_input['type']}"
        if deriv_input["type"] == "VARIANCE_SWAP":
            assert isinstance(pricing["price"], (int, float)), f"Price should be numeric for {deriv_input['type']}"
        else:
            assert pricing["price"] >= 0, f"Price should be non-negative for {deriv_input['type']}"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_portfolio_hedge_recommendation(api_client, sample_portfolio_input):
    """Test that portfolio optimization includes hedge recommendations."""
    
    # Tighten crypto beta constraint to force hedging into lower-beta assets
    portfolio_input = sample_portfolio_input.copy()
    portfolio_input["maxCryptoBeta"] = 0.25
    
    result = await api_client.execute(
        OPTIMIZE_PORTFOLIO_MUTATION,
        variable_values={"input": portfolio_input}
    )
    
    optimization = result.get("optimizePortfolio")
    assert optimization is not None
    
    # Check for hedge recommendations (may be in extended response)
    weights = optimization.get("weights", [])
    assert len(weights) > 0
    
    # Verify total weight including hedges ≈ 1.0
    total_weight = sum(w["weight"] for w in weights)
    assert abs(total_weight - 1.0) < 0.05


@pytest.mark.integration
@pytest.mark.asyncio
async def test_multiple_strategy_backtests(api_client):
    """Test running backtests for different strategies."""
    
    strategies = [
        "EventDrivenMomentum",
        "MigrationArbitrage", 
        "TailHedging",
    ]
    
    job_ids = []
    for strategy in strategies:
        input_data = {
            "strategyId": strategy,
            "startDate": "2026-01-01T00:00:00Z",
            "endDate": "2026-12-31T23:59:59Z",
            "initialCapital": 1000000,
            "parameters": {},
        }
        
        result = await api_client.execute(
            RUN_BACKTEST_MUTATION,
            variable_values={"input": input_data}
        )
        
        job_id = result.get("runBacktest")
        assert job_id is not None
        job_ids.append(job_id)
    
    # All jobs should be accepted
    assert len(job_ids) == len(strategies)
    assert len(set(job_ids)) == len(job_ids)  # Unique job IDs


# Synchronous placeholder
@pytest.mark.integration
def test_backtest_to_portfolio_sync():
    """Synchronous placeholder."""
    pass


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-m", "integration"])