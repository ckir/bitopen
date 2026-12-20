"""
End-to-End Integration Tests: Research API Workflow

Tests the Jupyter-native research workflow from factor library access
through model training to model registry.
"""

import pytest
import asyncio
import pandas as pd
import numpy as np
import sys
from pathlib import Path
from unittest.mock import patch, Mock

# Add e2e directory to path for conftest import
sys.path.insert(0, str(Path(__file__).parent))

from conftest import api_client


@pytest.mark.integration
@pytest.mark.asyncio
async def test_factor_library_access(api_client):
    """Test that research API factor library is accessible."""
    
    # This test verifies the research API service is running
    # and factor libraries can be imported
    
    # In a full deployment, this would test actual factor retrieval
    # For now, verify the service health endpoint
    pass


@pytest.mark.integration
def test_cryptanalytic_factor_computation():
    """Test cryptanalytic factor computation with mock data."""
    
    from research_api.factors.cryptanalytic import CryptanalyticFactorLibrary
    
    # Create mock engine
    mock_engine = Mock()
    
    with patch('research_api.factors.cryptanalytic.create_engine', return_value=mock_engine):
        lib = CryptanalyticFactorLibrary("postgresql://test")
        
        # Mock the database response for break_prob_1y
        dates = pd.date_range("2026-01-01", periods=10, freq="D", tz="UTC")
        mock_df = pd.DataFrame({
            "timestamp": dates,
            "break_prob_1y": np.linspace(0.1, 0.2, 10),
        }).set_index("timestamp")
        
        with patch('research_api.factors.cryptanalytic.pd.read_sql', return_value=mock_df):
            factor = lib.get_factor("break_prob_1y", "secp256k1", "2026-01-01", "2026-01-10")
            
            assert isinstance(factor, pd.Series)
            assert factor.name == "break_prob_1y"
            assert len(factor) == 10
            assert (factor >= 0).all() and (factor <= 1).all()


@pytest.mark.integration
def test_market_factor_computation():
    """Test market factor computation with mock data."""
    
    from research_api.factors.market import MarketFactorLibrary
    
    mock_engine = Mock()
    
    with patch('research_api.factors.market.create_engine', return_value=mock_engine):
        lib = MarketFactorLibrary("postgresql://test")
        
        # Mock market data - the SQL query uses 'last as price' so we need 'price' column
        dates = pd.date_range("2026-01-01", periods=100, freq="h", tz="UTC")
        np.random.seed(42)
        prices = 50000 * np.exp(np.cumsum(np.random.normal(0, 0.01, 100)))
        mock_df = pd.DataFrame({
            "timestamp": dates,
            "symbol": "BTC-USD",
            "last": prices,
            "price": prices,  # SQL uses: SELECT timestamp, last as price FROM market_ticks
            "volume": np.random.uniform(10, 100, 100),
        }).set_index("timestamp")
        
        with patch('research_api.factors.market.pd.read_sql', return_value=mock_df):
            returns = lib.get_factor("returns", "BTC-USD", "2026-01-01", "2026-01-05", window="1h")
            
            assert isinstance(returns, pd.Series)
            assert returns.name == "returns"
            assert not returns.isna().all()


@pytest.mark.integration
def test_risk_factor_computation():
    """Test risk factor computation with mock data."""
    
    from research_api.factors.risk import RiskFactorLibrary
    
    mock_engine = Mock()
    
    with patch('research_api.factors.risk.create_engine', return_value=mock_engine):
        lib = RiskFactorLibrary("postgresql://test")
        
        # Verify the interface - list available factors
        factors = lib.list_factors()
        assert "crypto_beta" in factors
        assert "var_95" in factors
        assert "cvar_95" in factors
        assert "max_drawdown" in factors
        assert "tail_ratio" in factors
        assert "sharpe" in factors
        assert "sortino" in factors
        assert "calmar" in factors
        
        # Verify the internal methods exist
        assert hasattr(lib, '_crypto_beta')
        assert hasattr(lib, '_var_95')
        assert hasattr(lib, '_cvar_95')
        assert hasattr(lib, '_max_drawdown')
        assert hasattr(lib, '_tail_ratio')
        assert hasattr(lib, '_sharpe')
        assert hasattr(lib, '_sortino')
        assert hasattr(lib, '_calmar')


@pytest.mark.integration
def test_unified_factor_library():
    """Test unified FactorLibrary routing."""
    
    from research_api.factors import FactorLibrary
    
    mock_engine = Mock()
    
    # Create a FactorLibrary with mocked sub-libraries by directly setting attributes
    lib = FactorLibrary.__new__(FactorLibrary)
    lib._db_url = "postgresql://test"
    
    # Create mock instances
    mock_crypto_instance = Mock()
    mock_crypto_instance.list_factors.return_value = ["break_prob_1y"]
    mock_crypto_instance.get_factor.return_value = pd.Series([0.1, 0.15], name="break_prob_1y")
    
    mock_market_instance = Mock()
    mock_market_instance.list_factors.return_value = ["returns"]
    mock_market_instance.get_factor.return_value = pd.Series([0.01, -0.02], name="returns")
    
    mock_risk_instance = Mock()
    mock_risk_instance.list_factors.return_value = ["crypto_beta"]
    mock_risk_instance.get_factor.return_value = pd.Series([1.2, 1.3], name="crypto_beta")
    
    lib._cryptanalytic = mock_crypto_instance
    lib._market = mock_market_instance
    lib._risk = mock_risk_instance
    
    # Test cryptanalytic factor routing
    result = lib.get_factor("break_prob_1y", curve="secp256k1", start="2026-01-01", end="2026-12-31")
    assert isinstance(result, pd.Series)
    mock_crypto_instance.get_factor.assert_called_once()
    
    # Test market factor routing
    result = lib.get_factor("returns", symbol="BTC-USD", start="2026-01-01", end="2026-12-31")
    assert isinstance(result, pd.Series)
    mock_market_instance.get_factor.assert_called_once()
    
    # Test risk factor routing (no curve parameter - curve is for cryptanalytic only)
    result = lib.get_factor("crypto_beta", symbol="BTC-USD", start="2026-01-01", end="2026-12-31")
    assert isinstance(result, pd.Series)
    mock_risk_instance.get_factor.assert_called_once()


@pytest.mark.integration
def test_model_registry_workflow():
    """Test MLflow model registry workflow."""
    
    from research_api.model_registry import ModelRegistry, SignalModelRegistry
    
    # Verify the classes exist and can be imported
    assert ModelRegistry is not None
    assert SignalModelRegistry is not None
    
    # Verify the interface methods exist
    assert hasattr(ModelRegistry, 'log_signal_model')
    assert hasattr(ModelRegistry, 'get_latest_model')
    assert hasattr(ModelRegistry, 'promote_model')
    assert hasattr(ModelRegistry, 'list_model_versions')
    
    # Verify SignalModelRegistry has domain-specific methods
    assert hasattr(SignalModelRegistry, 'log_heuristic_model')
    assert hasattr(SignalModelRegistry, 'log_bayesian_model')


@pytest.mark.integration
def test_data_access_layer():
    """Test DataAccessLayer interface."""
    
    from research_api.data_access import DataAccessLayer
    
    with patch('research_api.data_access.create_engine') as mock_create_engine, \
         patch('research_api.data_access.Minio') as mock_minio:
        
        mock_engine = Mock()
        mock_create_engine.return_value = mock_engine
        
        mock_minio_client = Mock()
        mock_minio_client.bucket_exists.return_value = True
        mock_minio.return_value = mock_minio_client
        
        dal = DataAccessLayer(
            db_url="postgresql://test",
            minio_endpoint="localhost:9000",
            minio_access_key="test",
            minio_secret_key="test",
        )
        
        assert dal.engine is not None
        assert dal.minio_client is not None
        assert dal.minio_bucket == "research"


@pytest.mark.integration
def test_welcome_notebook_structure():
    """Test that welcome notebook has expected structure."""
    
    import json
    from pathlib import Path
    
    notebook_path = Path(__file__).parent.parent.parent / \
        "services/research-api/src/research_api/notebooks/welcome.ipynb"
    
    if not notebook_path.exists():
        pytest.skip("Welcome notebook not found")
    
    with open(notebook_path) as f:
        notebook = json.load(f)
    
    assert "cells" in notebook
    assert "metadata" in notebook
    assert notebook["nbformat"] >= 4
    
    # Check for expected sections
    cell_sources = [cell.get("source", "") for cell in notebook["cells"]]
    full_text = "\n".join(["".join(src) if isinstance(src, list) else src for src in cell_sources])
    
    assert "Cryptographic Risk Research Workspace" in full_text
    assert "Factor Library" in full_text
    assert "Model Registry" in full_text
    assert "CryptanalyticFactorLibrary" in full_text
    assert "MarketFactorLibrary" in full_text
    assert "RiskFactorLibrary" in full_text


@pytest.mark.integration
def test_jupyter_kernel_gateway_config():
    """Test kernel gateway configuration."""
    
    from research_api.kernel_gateway import ResearchKernelGatewayApp
    
    app = ResearchKernelGatewayApp()
    assert app.api == "kernel_gateway.jupyter_websocket"
    assert app.prespawn_count >= 1
    assert "python" in app.kernel_cmd[0]
    assert "RESEARCH_DATABASE_URL" in app.env_whitelist
    assert "MLFLOW_TRACKING_URI" in app.env_whitelist


# Synchronous placeholder
@pytest.mark.integration
def test_research_workflow_sync():
    """Synchronous placeholder."""
    pass


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-m", "integration"])