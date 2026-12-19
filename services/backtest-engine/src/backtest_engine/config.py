"""Configuration for backtest engine"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from pydantic_settings import BaseSettings
from pydantic import Field


@dataclass
class BacktestConfig:
    """Configuration for a backtest run"""
    initial_cash: float = 1_000_000
    commission_bps: float = 10.0  # 10 basis points (spot)
    options_commission_bps: float = 50.0  # 50 basis points (options)
    slippage_bps: float = 0.5    # 0.5 basis points
    max_position_size: float = 0.2  # 20% max position
    lookback_days: int = 252
    risk_free_rate: float = 0.05
    
    # Data sources
    timescaledb_url: str = "postgresql://postgres:password@timescaledb:5432/crypto_risk"
    market_data_grpc: str = "market-data-service:9091"
    
    # Output
    output_bucket: str = "backtest-results"
    save_equity_curve: bool = True
    save_trades: bool = True


class Settings(BaseSettings):
    """Application settings from environment"""
    
    # Database
    timescaledb_url: str = Field(
        default="postgresql://postgres:password@timescaledb:5432/crypto_risk",
        description="TimescaleDB connection URL"
    )
    
    # Kafka
    kafka_brokers: str = Field(
        default="kafka:9092",
        description="Kafka broker list"
    )
    signals_topic: str = Field(
        default="signals.v1",
        description="Kafka topic for signals"
    )
    market_ticks_topic: str = Field(
        default="market.ticks.v1",
        description="Kafka topic for market ticks"
    )
    
    # Market Data gRPC
    market_data_grpc_host: str = Field(
        default="market-data-service",
        description="Market data service gRPC host"
    )
    market_data_grpc_port: int = Field(
        default=9091,
        description="Market data service gRPC port"
    )
    
    # MinIO
    minio_endpoint: str = Field(
        default="minio:9000",
        description="MinIO endpoint"
    )
    minio_access_key: str = Field(
        default="minioadmin",
        description="MinIO access key"
    )
    minio_secret_key: str = Field(
        default="minioadmin",
        description="MinIO secret key"
    )
    minio_bucket: str = Field(
        default="backtest-results",
        description="MinIO bucket for results"
    )
    
    # Ray
    ray_address: str = Field(
        default="ray://ray-head:10001",
        description="Ray cluster address"
    )
    ray_namespace: str = Field(
        default="backtest",
        description="Ray namespace"
    )
    
    # Metrics
    metrics_port: int = Field(
        default=9090,
        description="Prometheus metrics port"
    )
    
    # Logging
    log_level: str = Field(
        default="INFO",
        description="Log level"
    )
    log_format: str = Field(
        default="json",
        description="Log format (json or text)"
    )
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False


# Global settings instance
settings = Settings()