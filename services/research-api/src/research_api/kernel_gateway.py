"""
Jupyter Kernel Gateway Configuration

This module provides the kernel gateway application entry point.
Run with: `python -m research_api.kernel_gateway`
"""

import os
from kernel_gateway.gatewayapp import KernelGatewayApp


class ResearchKernelGatewayApp(KernelGatewayApp):
    """Custom Kernel Gateway for Cryptographic Risk Research."""
    
    # API configuration
    api = "kernel_gateway.jupyter_websocket"
    
    # Seed notebook for new kernels
    seed_uri = os.environ.get(
        "SEED_NOTEBOOK",
        "/home/jovyan/notebooks/welcome.ipynb"
    )
    
    # Pre-spawn kernels for faster startup
    prespawn_count = int(os.environ.get("PRESPAWN_COUNT", "2"))
    
    # Kernel command
    kernel_cmd = ["python", "-m", "ipykernel_launcher", "-f", "{connection_file}"]
    
    # Kernel environment
    env_whitelist = [
        "RESEARCH_DATABASE_URL",
        "MINIO_ENDPOINT",
        "MINIO_BUCKET",
        "MLFLOW_TRACKING_URI",
        "KAFKA_BOOTSTRAP_SERVERS",
    ]
    
    # CORS
    allow_origin = os.environ.get(
        "KERNEL_GATEWAY_ALLOWED_ORIGINS",
        "http://localhost:3000",
    )
    allow_credentials = True
    allow_headers = ["Content-Type", "Authorization"]
    
    # Authentication (optional - can be disabled for development)
    auth_token = os.environ.get("KERNEL_GATEWAY_TOKEN", "")


def main():
    """Entry point for kernel gateway."""
    token = os.environ.get("KERNEL_GATEWAY_TOKEN", "")
    dev_unsafe = os.environ.get("DEV_UNSAFE_NO_AUTH", "").lower() == "true"
    if not dev_unsafe and len(token) < 32:
        raise RuntimeError(
            "KERNEL_GATEWAY_TOKEN must be set and at least 32 characters long "
            "(or set DEV_UNSAFE_NO_AUTH=true for local development)"
        )
    app = ResearchKernelGatewayApp()
    app.initialize()
    app.start()


if __name__ == "__main__":
    main()