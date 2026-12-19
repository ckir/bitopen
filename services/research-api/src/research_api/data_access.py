"""
Data Access Layer - Unified interface for TimescaleDB, MinIO, and Kafka.

Provides:
- TimescaleDB query helpers with connection pooling
- MinIO/S3 object storage for model artifacts and datasets
- Kafka consumer/producer for real-time data
- Dataset versioning and caching
"""

import logging
import os
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Generator, Optional
from urllib.parse import urlparse

import boto3
import pandas as pd
from botocore.config import Config
from minio import Minio
from minio.error import S3Error
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

logger = logging.getLogger(__name__)


class DataAccessLayer:
    """
    Unified data access layer for the research platform.
    
    Manages connections to:
    - TimescaleDB (signals, market data, backtest results)
    - MinIO/S3 (model artifacts, datasets, notebooks)
    - Kafka (real-time signal streams)
    """
    
    def __init__(
        self,
        db_url: str,
        minio_endpoint: str,
        minio_access_key: str,
        minio_secret_key: str,
        minio_secure: bool = False,
        minio_bucket: str = "research",
        kafka_bootstrap_servers: str | None = None,
    ):
        """
        Initialize data access layer.
        
        Args:
            db_url: PostgreSQL/TimescaleDB connection URL
            minio_endpoint: MinIO endpoint (host:port)
            minio_access_key: MinIO access key
            minio_secret_key: MinIO secret key
            minio_secure: Use HTTPS for MinIO
            minio_bucket: Default bucket name
            kafka_bootstrap_servers: Kafka bootstrap servers (optional)
        """
        # Database
        self.engine: Engine = create_engine(
            db_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=10,
        )
        self.Session = sessionmaker(bind=self.engine)
        
        # MinIO
        self.minio_client = Minio(
            minio_endpoint,
            access_key=minio_access_key,
            secret_key=minio_secret_key,
            secure=minio_secure,
        )
        self.minio_bucket = minio_bucket
        self._ensure_bucket_exists()
        
        # S3 client for MLflow artifacts (uses same credentials)
        parsed = urlparse(f"http://{minio_endpoint}")
        self.s3_client = boto3.client(
            "s3",
            endpoint_url=f"http://{minio_endpoint}",
            aws_access_key_id=minio_access_key,
            aws_secret_access_key=minio_secret_key,
            config=Config(signature_version="s3v4"),
            region_name="us-east-1",
        )
        
        # Kafka (lazy init)
        self._kafka_bootstrap_servers = kafka_bootstrap_servers
        self._kafka_producer = None
        self._kafka_consumer = None
    
    def _ensure_bucket_exists(self) -> None:
        """Ensure default bucket exists."""
        try:
            if not self.minio_client.bucket_exists(self.minio_bucket):
                self.minio_client.make_bucket(self.minio_bucket)
                logger.info(f"Created bucket: {self.minio_bucket}")
        except S3Error as e:
            logger.error(f"Failed to ensure bucket exists: {e}")
            raise
    
    # --- Database methods ---
    
    @contextmanager
    def session(self) -> Generator:
        """Provide a transactional scope around a series of operations."""
        session = self.Session()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
    
    def execute_query(self, sql: str, params: dict | None = None) -> pd.DataFrame:
        """Execute SQL query and return DataFrame."""
        with self.engine.connect() as conn:
            return pd.read_sql(text(sql), conn, params=params)
    
    def execute_scalar(self, sql: str, params: dict | None = None) -> Any:
        """Execute SQL and return single scalar value."""
        with self.engine.connect() as conn:
            result = conn.execute(text(sql), params or {})
            return result.scalar()
    
    def execute_update(self, sql: str, params: dict | None = None) -> int:
        """Execute UPDATE/INSERT/DELETE and return row count."""
        with self.engine.connect() as conn:
            result = conn.execute(text(sql), params or {})
            conn.commit()
            return result.rowcount
    
    def get_signals(
        self,
        curve: str,
        start: datetime,
        end: datetime,
        min_confidence: float = 0.0,
    ) -> pd.DataFrame:
        """Get signals for a curve in date range."""
        sql = """
        SELECT *
        FROM signals
        WHERE curve = :curve
          AND timestamp BETWEEN :start AND :end
          AND confidence >= :min_confidence
        ORDER BY timestamp
        """
        return self.execute_query(sql, {
            "curve": curve,
            "start": start,
            "end": end,
            "min_confidence": min_confidence,
        })
    
    def get_market_data(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
        freq: str | None = None,
    ) -> pd.DataFrame:
        """Get market ticks for a symbol."""
        sql = """
        SELECT *
        FROM market_ticks
        WHERE symbol = :symbol
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = self.execute_query(sql, {"symbol": symbol, "start": start, "end": end})
        
        if freq and not df.empty:
            df = df.set_index("timestamp").resample(freq).last().dropna().reset_index()
        
        return df
    
    def get_backtest_results(self, strategy_id: str) -> pd.DataFrame:
        """Get backtest results for a strategy."""
        sql = """
        SELECT *
        FROM backtest_results
        WHERE strategy_id = :strategy_id
        ORDER BY created_at DESC
        """
        return self.execute_query(sql, {"strategy_id": strategy_id})
    
    def get_portfolio_weights(self, portfolio_id: str) -> pd.DataFrame:
        """Get portfolio optimization weights."""
        sql = """
        SELECT *
        FROM portfolio_weights
        WHERE portfolio_id = :portfolio_id
        ORDER BY timestamp
        """
        return self.execute_query(sql, {"portfolio_id": portfolio_id})
    
    # --- MinIO/S3 methods ---
    
    def upload_file(
        self,
        file_path: str,
        object_name: str | None = None,
        bucket: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> str:
        """
        Upload file to MinIO.
        
        Returns:
            Object URL (s3://bucket/object)
        """
        bucket = bucket or self.minio_bucket
        object_name = object_name or os.path.basename(file_path)
        
        self.minio_client.fput_object(
            bucket,
            object_name,
            file_path,
            metadata=metadata,
        )
        
        return f"s3://{bucket}/{object_name}"
    
    def download_file(
        self,
        object_name: str,
        file_path: str,
        bucket: str | None = None,
    ) -> None:
        """Download file from MinIO."""
        bucket = bucket or self.minio_bucket
        self.minio_client.fget_object(bucket, object_name, file_path)
    
    def upload_dataframe(
        self,
        df: pd.DataFrame,
        object_name: str,
        bucket: str | None = None,
        format: str = "parquet",
        **kwargs: Any,
    ) -> str:
        """Upload DataFrame to MinIO."""
        bucket = bucket or self.minio_bucket
        
        import io
        buffer = io.BytesIO()
        
        if format == "parquet":
            df.to_parquet(buffer, **kwargs)
        elif format == "csv":
            df.to_csv(buffer, index=False, **kwargs)
        elif format == "json":
            df.to_json(buffer, orient="records", **kwargs)
        else:
            raise ValueError(f"Unsupported format: {format}")
        
        buffer.seek(0)
        
        self.minio_client.put_object(
            bucket,
            object_name,
            buffer,
            length=buffer.getbuffer().nbytes,
            content_type="application/octet-stream",
        )
        
        return f"s3://{bucket}/{object_name}"
    
    def download_dataframe(
        self,
        object_name: str,
        bucket: str | None = None,
        format: str = "parquet",
        **kwargs: Any,
    ) -> pd.DataFrame:
        """Download DataFrame from MinIO."""
        bucket = bucket or self.minio_bucket
        
        response = self.minio_client.get_object(bucket, object_name)
        data = response.read()
        response.close()
        response.release_conn()
        
        import io
        buffer = io.BytesIO(data)
        
        if format == "parquet":
            return pd.read_parquet(buffer, **kwargs)
        elif format == "csv":
            return pd.read_csv(buffer, **kwargs)
        elif format == "json":
            return pd.read_json(buffer, orient="records", **kwargs)
        else:
            raise ValueError(f"Unsupported format: {format}")
    
    def list_objects(
        self,
        prefix: str = "",
        bucket: str | None = None,
        recursive: bool = True,
    ) -> list[dict[str, Any]]:
        """List objects in bucket."""
        bucket = bucket or self.minio_bucket
        objects = self.minio_client.list_objects(bucket, prefix=prefix, recursive=recursive)
        return [
            {
                "name": obj.object_name,
                "size": obj.size,
                "last_modified": obj.last_modified,
                "etag": obj.etag,
            }
            for obj in objects
        ]
    
    def delete_object(self, object_name: str, bucket: str | None = None) -> None:
        """Delete object from MinIO."""
        bucket = bucket or self.minio_bucket
        self.minio_client.remove_object(bucket, object_name)
    
    # --- Dataset versioning ---
    
    def save_dataset(
        self,
        df: pd.DataFrame,
        name: str,
        version: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """
        Save versioned dataset.
        
        Args:
            df: DataFrame to save
            name: Dataset name
            version: Version string (auto-generated if not provided)
            metadata: Additional metadata
            
        Returns:
            S3 URI of saved dataset
        """
        if version is None:
            version = datetime.now().strftime("%Y%m%d-%H%M%S")
        
        object_name = f"datasets/{name}/v{version}.parquet"
        
        # Save metadata as separate JSON
        if metadata:
            import json
            import io
            meta_buffer = io.BytesIO(json.dumps(metadata, default=str).encode())
            self.minio_client.put_object(
                self.minio_bucket,
                f"datasets/{name}/v{version}.meta.json",
                meta_buffer,
                length=meta_buffer.getbuffer().nbytes,
            )
        
        return self.upload_dataframe(df, object_name)
    
    def load_dataset(
        self,
        name: str,
        version: str = "latest",
    ) -> pd.DataFrame:
        """
        Load versioned dataset.
        
        Args:
            name: Dataset name
            version: Version string or "latest"
            
        Returns:
            DataFrame
        """
        if version == "latest":
            # Find latest version
            objects = self.list_objects(prefix=f"datasets/{name}/")
            versions = [
                obj["name"].split("/")[-1].replace(".parquet", "").replace("v", "")
                for obj in objects
                if obj["name"].endswith(".parquet")
            ]
            if not versions:
                raise ValueError(f"No versions found for dataset: {name}")
            version = max(versions)
        
        object_name = f"datasets/{name}/v{version}.parquet"
        return self.download_dataframe(object_name)
    
    def list_dataset_versions(self, name: str) -> list[str]:
        """List available versions for a dataset."""
        objects = self.list_objects(prefix=f"datasets/{name}/")
        versions = [
            obj["name"].split("/")[-1].replace(".parquet", "").replace("v", "")
            for obj in objects
            if obj["name"].endswith(".parquet")
        ]
        return sorted(versions)
    
    # --- Kafka methods (lazy init) ---
    
    def get_kafka_producer(self):
        """Get or create Kafka producer."""
        if self._kafka_producer is None and self._kafka_bootstrap_servers:
            from kafka import KafkaProducer
            import json
            
            self._kafka_producer = KafkaProducer(
                bootstrap_servers=self._kafka_bootstrap_servers,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k else None,
                acks="all",
                retries=3,
            )
        return self._kafka_producer
    
    def get_kafka_consumer(
        self,
        topics: list[str],
        group_id: str,
        auto_offset_reset: str = "latest",
    ):
        """Get or create Kafka consumer."""
        if self._kafka_consumer is None and self._kafka_bootstrap_servers:
            from kafka import KafkaConsumer
            import json
            
            self._kafka_consumer = KafkaConsumer(
                *topics,
                bootstrap_servers=self._kafka_bootstrap_servers,
                group_id=group_id,
                auto_offset_reset=auto_offset_reset,
                value_deserializer=lambda m: json.loads(m.decode("utf-8")),
                key_deserializer=lambda k: k.decode("utf-8") if k else None,
                enable_auto_commit=True,
            )
        return self._kafka_consumer
    
    def send_signal(self, signal: dict[str, Any], topic: str = "signals.v1") -> None:
        """Send signal to Kafka."""
        producer = self.get_kafka_producer()
        if producer:
            producer.send(topic, value=signal, key=signal.get("curve"))
            producer.flush()
    
    def close(self) -> None:
        """Close all connections."""
        self.engine.dispose()
        if self._kafka_producer:
            self._kafka_producer.close()
        if self._kafka_consumer:
            self._kafka_consumer.close()