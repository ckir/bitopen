"""Security tests for research-api."""

import importlib
from unittest.mock import MagicMock, patch

import pytest


def test_startup_refuses_empty_token(monkeypatch):
    """kernel_gateway.main() raises RuntimeError when KERNEL_GATEWAY_TOKEN is unset or < 32 chars, unless DEV_UNSAFE_NO_AUTH=true."""
    from research_api import kernel_gateway

    # Unset token
    monkeypatch.delenv("KERNEL_GATEWAY_TOKEN", raising=False)
    monkeypatch.delenv("DEV_UNSAFE_NO_AUTH", raising=False)
    with pytest.raises(RuntimeError):
        kernel_gateway.main()

    # Short token (< 32 chars)
    monkeypatch.setenv("KERNEL_GATEWAY_TOKEN", "short-token")
    with pytest.raises(RuntimeError):
        kernel_gateway.main()

    # DEV_UNSAFE_NO_AUTH=true allows startup without token
    monkeypatch.delenv("KERNEL_GATEWAY_TOKEN", raising=False)
    monkeypatch.setenv("DEV_UNSAFE_NO_AUTH", "true")
    with patch.object(kernel_gateway, "ResearchKernelGatewayApp") as mock_app_cls:
        mock_app = MagicMock()
        mock_app_cls.return_value = mock_app
        kernel_gateway.main()
        mock_app.initialize.assert_called_once()
        mock_app.start.assert_called_once()


def test_cors_not_wildcard(monkeypatch):
    """ResearchKernelGatewayApp.allow_origin equals KERNEL_GATEWAY_ALLOWED_ORIGINS (default 'http://localhost:3000') and is never '*'."""
    from research_api import kernel_gateway

    monkeypatch.delenv("KERNEL_GATEWAY_ALLOWED_ORIGINS", raising=False)
    importlib.reload(kernel_gateway)
    assert kernel_gateway.ResearchKernelGatewayApp.allow_origin == "http://localhost:3000"
    assert kernel_gateway.ResearchKernelGatewayApp.allow_origin != "*"

    monkeypatch.setenv("KERNEL_GATEWAY_ALLOWED_ORIGINS", "https://app.example.com")
    importlib.reload(kernel_gateway)
    assert kernel_gateway.ResearchKernelGatewayApp.allow_origin == "https://app.example.com"
    assert kernel_gateway.ResearchKernelGatewayApp.allow_origin != "*"


def test_env_whitelist_has_no_admin_secrets():
    """MINIO_SECRET_KEY, MINIO_ACCESS_KEY, and DATABASE_URL are not in env_whitelist; RESEARCH_DATABASE_URL is used instead."""
    from research_api.kernel_gateway import ResearchKernelGatewayApp

    whitelist = ResearchKernelGatewayApp.env_whitelist
    assert "MINIO_SECRET_KEY" not in whitelist
    assert "MINIO_ACCESS_KEY" not in whitelist
    assert "DATABASE_URL" not in whitelist
    assert "RESEARCH_DATABASE_URL" in whitelist


def test_execute_update_removed():
    """DataAccessLayer has no execute_update method."""
    from research_api.data_access import DataAccessLayer

    assert not hasattr(DataAccessLayer, "execute_update")


def test_load_model_rejects_unsigned_artifact(monkeypatch, tmp_path):
    """Loading an MLflow run without a valid artifact_hmac_sha256 tag raises UntrustedModelError."""
    from research_api.model_registry import ModelRegistry, UntrustedModelError

    monkeypatch.setenv("MODEL_SIGNING_KEY", "test-secret-signing-key-32-bytes!")

    with patch("research_api.model_registry.mlflow"), patch(
        "research_api.model_registry.MlflowClient"
    ) as mock_client_cls:
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client

        # Run without artifact_hmac_sha256 tag
        mock_run = MagicMock()
        mock_run.info.run_id = "run-123"
        mock_run.data.tags = {}
        mock_client.get_run.return_value = mock_run

        registry = ModelRegistry(tracking_uri="http://localhost:5000")
        with pytest.raises(UntrustedModelError):
            registry.load_model("runs:/run-123/model")
