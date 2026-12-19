"""Configuration for portfolio optimizer."""

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    """Application settings."""
    
    # Database
    database_url: str = Field(
        default="postgresql://postgres:postgres@localhost:5432/crypto_risk",
        description="PostgreSQL connection URL"
    )
    
    # Redis
    redis_url: str = Field(
        default="redis://localhost:6379/0",
        description="Redis connection URL"
    )
    
    # Optimization defaults
    default_confidence_level: float = Field(
        default=0.95,
        description="Default CVaR confidence level"
    )
    default_lookback_days: int = Field(
        default=90,
        description="Default lookback window for beta estimation"
    )
    default_max_weight: float = Field(
        default=0.5,
        description="Default maximum weight per asset"
    )
    default_max_crypto_beta: float = Field(
        default=0.3,
        description="Default maximum portfolio cryptographic beta"
    )
    default_min_expected_return: float = Field(
        default=0.05,
        description="Default minimum expected portfolio return (annualized)"
    )
    
    # Hedge defaults
    default_max_hedge_cost_bps: float = Field(
        default=200,
        description="Default maximum hedge cost in basis points"
    )
    
    # Service
    service_port: int = Field(
        default=8080,
        description="Service HTTP port"
    )
    
    # Prometheus
    metrics_port: int = Field(
        default=9090,
        description="Prometheus metrics port"
    )
    
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )


settings = Settings()