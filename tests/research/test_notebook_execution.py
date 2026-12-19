"""
Tests for Jupyter Notebook Execution in Research Environment
"""

import pytest
import os
import tempfile
from pathlib import Path

# These tests require jupyter-client and a kernel
# They are integration-style tests that verify the notebook environment works


class TestNotebookEnvironment:
    """Tests for notebook execution environment."""
    
    def test_research_api_importable(self):
        """Test that research_api package can be imported."""
        # This test verifies the package structure is correct
        import research_api
        assert hasattr(research_api, 'CryptanalyticFactorLibrary')
        assert hasattr(research_api, 'MarketFactorLibrary')
        assert hasattr(research_api, 'RiskFactorLibrary')
        assert hasattr(research_api, 'FactorLibrary')
        assert hasattr(research_api, 'ModelRegistry')
        assert hasattr(research_api, 'DataAccessLayer')
    
    def test_factor_libraries_importable(self):
        """Test that factor libraries can be imported."""
        from research_api.factors import (
            CryptanalyticFactorLibrary,
            MarketFactorLibrary,
            RiskFactorLibrary,
        )
        
        # Verify classes exist
        assert CryptanalyticFactorLibrary is not None
        assert MarketFactorLibrary is not None
        assert RiskFactorLibrary is not None
    
    def test_welcome_notebook_exists(self):
        """Test that welcome notebook exists."""
        notebook_path = Path(__file__).parent.parent.parent / \
            "services/research-api/src/research_api/notebooks/welcome.ipynb"
        
        # In CI, the path might be different
        if not notebook_path.exists():
            # Try alternative path
            notebook_path = Path("/home/user/Development/Python/bitopen/services/research-api/src/research_api/notebooks/welcome.ipynb")
        
        assert notebook_path.exists(), f"Welcome notebook not found at {notebook_path}"
    
    def test_welcome_notebook_valid_json(self):
        """Test that welcome notebook is valid JSON."""
        import json
        
        notebook_path = Path(__file__).parent.parent.parent / \
            "services/research-api/src/research_api/notebooks/welcome.ipynb"
        
        if not notebook_path.exists():
            notebook_path = Path("/home/user/Development/Python/bitopen/services/research-api/src/research_api/notebooks/welcome.ipynb")
        
        with open(notebook_path) as f:
            notebook = json.load(f)
        
        assert "cells" in notebook
        assert "metadata" in notebook
        assert notebook["nbformat"] >= 4
        assert len(notebook["cells"]) > 0
        
        # Check for expected cells
        cell_types = [cell["cell_type"] for cell in notebook["cells"]]
        assert "markdown" in cell_types
        assert "code" in cell_types


class TestKernelGatewayConfig:
    """Tests for kernel gateway configuration."""
    
    def test_kernel_gateway_module_exists(self):
        """Test that kernel_gateway module exists."""
        from research_api import kernel_gateway
        assert hasattr(kernel_gateway, 'ResearchKernelGatewayApp')
        assert hasattr(kernel_gateway, 'main')
    
    def test_kernel_gateway_app_config(self):
        """Test kernel gateway app configuration."""
        from research_api.kernel_gateway import ResearchKernelGatewayApp
        
        app = ResearchKernelGatewayApp()
        assert app.api == "kernel_gateway.jupyter_websocket"
        assert app.prespawn_count >= 1
        assert "python" in app.kernel_cmd[0]


class TestDataAccessLayer:
    """Tests for DataAccessLayer."""
    
    def test_data_access_layer_importable(self):
        """Test DataAccessLayer can be imported."""
        from research_api.data_access import DataAccessLayer
        assert DataAccessLayer is not None
    
    @pytest.mark.integration
    def test_data_access_layer_init(self):
        """Test DataAccessLayer initialization (requires MinIO)."""
        # This test requires actual MinIO connection
        # Skip in unit test environment
        pytest.skip("Requires MinIO connection")


class TestModelRegistry:
    """Tests for ModelRegistry."""
    
    def test_model_registry_importable(self):
        """Test ModelRegistry can be imported."""
        from research_api.model_registry import ModelRegistry, SignalModelRegistry
        assert ModelRegistry is not None
        assert SignalModelRegistry is not None


# Pytest configuration for async tests
@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    import asyncio
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])