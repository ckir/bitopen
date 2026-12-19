"""Signal engine configuration."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Signal engine settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Kafka
    kafka_bootstrap_servers: str = "localhost:9092"
    kafka_input_topic: str = "cryptanalytic.events.v1"
    kafka_output_topic: str = "signals.v1"
    kafka_dlq_topic: str = "cryptanalytic.events.dlq.v1"
    kafka_consumer_group: str = "signal-engine"
    kafka_enable_auto_commit: bool = False

    # Database
    database_url: str = "postgresql://postgres:postgres@localhost:5432/cryptorisk"
    database_pool_size: int = 10

    # Processing
    batch_size: int = 100
    poll_timeout_ms: int = 1000

    # Scoring
    base_prior_alpha: float = 1.0
    base_prior_beta: float = 99.0
    bayesian_k: float = 3.0
    bayesian_half_life_days: float = 180.0
    model_version: str = "heuristic-v1"

    # Metrics
    prometheus_port: int = 9090

    # Logging
    log_level: str = "INFO"
    log_json: bool = True


settings = Settings()