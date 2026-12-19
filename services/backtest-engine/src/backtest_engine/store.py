"""Result store for backtest jobs and MinIO/S3 persistence."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from typing import Any, Dict, Optional

import structlog

logger = structlog.get_logger()


@dataclass
class BacktestJobRecord:
    """Stored state for a backtest job."""

    job_id: str
    status: str  # RUNNING, SUCCEEDED, FAILED
    created_by: str = "system"
    metrics: Optional[Dict[str, Any]] = None
    equity_curve_uri: Optional[str] = None
    completed_at: Optional[datetime] = None
    error: Optional[str] = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class BacktestResultStore:
    """Stores backtest job status, metrics, and optional MinIO/S3 equity curves."""

    def __init__(
        self,
        minio_endpoint: Optional[str] = None,
        minio_access_key: Optional[str] = None,
        minio_secret_key: Optional[str] = None,
        minio_bucket: str = "backtest-results",
    ):
        self._jobs: Dict[str, BacktestJobRecord] = {}
        self.minio_endpoint = minio_endpoint
        self.minio_access_key = minio_access_key
        self.minio_secret_key = minio_secret_key
        self.minio_bucket = minio_bucket

    def create_job(self, job_id: str, created_by: str = "system") -> BacktestJobRecord:
        record = BacktestJobRecord(
            job_id=job_id,
            status="RUNNING",
            created_by=created_by,
        )
        self._jobs[job_id] = record
        return record

    def get_job(self, job_id: str) -> Optional[BacktestJobRecord]:
        return self._jobs.get(job_id)

    def complete_job(
        self,
        job_id: str,
        metrics: Dict[str, Any],
        equity_curve: Optional[Any] = None,
    ) -> BacktestJobRecord:
        record = self._jobs.get(job_id)
        if record is None:
            record = self.create_job(job_id)

        record.status = "SUCCEEDED"
        record.metrics = metrics
        record.completed_at = datetime.now(timezone.utc)

        if equity_curve is not None and self.minio_endpoint:
            record.equity_curve_uri = self._upload_to_s3(job_id, metrics, equity_curve)

        return record

    def fail_job(self, job_id: str, error: str) -> BacktestJobRecord:
        record = self._jobs.get(job_id)
        if record is None:
            record = self.create_job(job_id)

        record.status = "FAILED"
        record.error = error
        record.completed_at = datetime.now(timezone.utc)
        return record

    def _upload_to_s3(self, job_id: str, metrics: Dict[str, Any], equity_curve: Any) -> Optional[str]:
        """Upload backtest_results JSON (metrics + equity curve) to MinIO/S3 when configured."""
        try:
            import boto3  # type: ignore
        except ImportError:
            logger.debug("boto3 not installed; skipping MinIO/S3 upload", job_id=job_id)
            return None

        endpoint_url = (
            self.minio_endpoint
            if self.minio_endpoint and self.minio_endpoint.startswith(("http://", "https://"))
            else f"http://{self.minio_endpoint}"
        )
        key = f"backtest_results/{job_id}.json"
        payload = {
            "job_id": job_id,
            "metrics": metrics,
            "equity_curve": equity_curve.to_dict() if hasattr(equity_curve, "to_dict") else equity_curve,
        }
        try:
            client = boto3.client(
                "s3",
                endpoint_url=endpoint_url,
                aws_access_key_id=self.minio_access_key,
                aws_secret_access_key=self.minio_secret_key,
            )
            client.put_object(
                Bucket=self.minio_bucket,
                Key=key,
                Body=json.dumps(payload, default=str).encode("utf-8"),
                ContentType="application/json",
            )
            return f"s3://{self.minio_bucket}/{key}"
        except Exception as exc:
            logger.warning("Failed to upload backtest_results to MinIO/S3", job_id=job_id, error=str(exc))
            return None
