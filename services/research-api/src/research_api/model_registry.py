"""
Model Registry - MLflow integration for signal model versioning and deployment.

Provides:
- Model logging with parameters, metrics, and artifacts
- Model retrieval and loading
- Model promotion (staging -> production)
- Experiment tracking
"""

import hashlib
import hmac
import logging
import os
from pathlib import Path
from typing import Any, Optional

import mlflow
import mlflow.sklearn
import mlflow.pyfunc
from mlflow.tracking import MlflowClient
from mlflow.entities import ViewType
import pandas as pd

logger = logging.getLogger(__name__)


class UntrustedModelError(Exception):
    """Raised when a model artifact fails HMAC-SHA256 signature verification."""


def _compute_dir_hmac(directory: Path, key: bytes) -> str:
    """Compute HMAC-SHA256 over all files in directory sorted by relative path."""
    mac = hmac.new(key, digestmod=hashlib.sha256)
    for file_path in sorted(p for p in directory.rglob("*") if p.is_file()):
        rel = file_path.relative_to(directory).as_posix().encode("utf-8")
        mac.update(rel)
        mac.update(b"\x00")
        with file_path.open("rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                mac.update(chunk)
    return mac.hexdigest()


class ModelRegistry:
    """
    MLflow-based model registry for signal models and risk models.
    
    Supports:
    - sklearn models (signal classifiers, regressors)
    - Custom pyfunc models (composite pipelines)
    - Model versioning and staging
    - Artifact storage (MinIO/S3 compatible)
    """
    
    def __init__(
        self,
        tracking_uri: str,
        registry_uri: str | None = None,
        artifact_root: str | None = None,
    ):
        """
        Initialize model registry.
        
        Args:
            tracking_uri: MLflow tracking server URI
            registry_uri: MLflow model registry URI (optional, uses tracking_uri if not provided)
            artifact_root: Root artifact URI (e.g., s3://bucket/mlflow)
        """
        mlflow.set_tracking_uri(tracking_uri)
        if registry_uri:
            mlflow.set_registry_uri(registry_uri)
        
        self.client = MlflowClient(tracking_uri=tracking_uri)
        self.tracking_uri = tracking_uri
        self.artifact_root = artifact_root
    
    def log_signal_model(
        self,
        model: Any,
        experiment_name: str,
        run_name: str | None = None,
        params: dict[str, Any] | None = None,
        metrics: dict[str, float] | None = None,
        artifacts: list[str] | None = None,
        tags: dict[str, str] | None = None,
        model_name: str | None = None,
        signature: Any | None = None,
        input_example: Any | None = None,
    ) -> str:
        """
        Log a signal model to MLflow.
        
        Args:
            model: Trained model (sklearn, xgboost, lightgbm, or pyfunc)
            experiment_name: MLflow experiment name
            run_name: Optional run name
            params: Model parameters
            metrics: Evaluation metrics
            artifacts: List of artifact file paths to log
            tags: Tags for the run
            model_name: Optional registered model name
            signature: MLflow model signature
            input_example: Input example for model validation
            
        Returns:
            Run ID
        """
        # Create or get experiment
        experiment = self.client.get_experiment_by_name(experiment_name)
        if experiment is None:
            experiment_id = self.client.create_experiment(
                experiment_name,
                artifact_location=self.artifact_root,
            )
        else:
            experiment_id = experiment.experiment_id
        
        with mlflow.start_run(experiment_id=experiment_id, run_name=run_name) as run:
            # Log parameters
            if params:
                mlflow.log_params(params)
            
            # Log metrics
            if metrics:
                mlflow.log_metrics(metrics)
            
            # Log tags
            if tags:
                mlflow.set_tags(tags)
            
            # Log artifacts
            if artifacts:
                for artifact in artifacts:
                    mlflow.log_artifact(artifact)
            
            # Log model
            if model_name:
                mlflow.sklearn.log_model(
                    model,
                    "model",
                    registered_model_name=model_name,
                    signature=signature,
                    input_example=input_example,
                )
            else:
                mlflow.sklearn.log_model(
                    model,
                    "model",
                    signature=signature,
                    input_example=input_example,
                )
            
            run_id = run.info.run_id
            self._sign_run_model(run_id, "model")
            logger.info(f"Logged model to run {run_id} in experiment {experiment_name}")
            return run_id
    
    def log_custom_model(
        self,
        model: Any,
        experiment_name: str,
        run_name: str | None = None,
        params: dict[str, Any] | None = None,
        metrics: dict[str, float] | None = None,
        artifacts: list[str] | None = None,
        tags: dict[str, str] | None = None,
        model_name: str | None = None,
        python_model: Any = None,
        conda_env: dict | str | None = None,
    ) -> str:
        """Log a custom pyfunc model."""
        experiment = self.client.get_experiment_by_name(experiment_name)
        if experiment is None:
            experiment_id = self.client.create_experiment(
                experiment_name,
                artifact_location=self.artifact_root,
            )
        else:
            experiment_id = experiment.experiment_id
        
        with mlflow.start_run(experiment_id=experiment_id, run_name=run_name) as run:
            if params:
                mlflow.log_params(params)
            if metrics:
                mlflow.log_metrics(metrics)
            if tags:
                mlflow.set_tags(tags)
            if artifacts:
                for artifact in artifacts:
                    mlflow.log_artifact(artifact)
            
            mlflow.pyfunc.log_model(
                "model",
                python_model=python_model or model,
                conda_env=conda_env,
                registered_model_name=model_name,
            )
            
            self._sign_run_model(run.info.run_id, "model")
            return run.info.run_id

    def _get_signing_key(self) -> bytes:
        """Return MODEL_SIGNING_KEY bytes or raise UntrustedModelError."""
        key = os.environ.get("MODEL_SIGNING_KEY", "")
        if not key:
            raise UntrustedModelError("MODEL_SIGNING_KEY environment variable is not set")
        return key.encode("utf-8")

    def _sign_run_model(self, run_id: str, artifact_path: str = "model") -> None:
        """Sign logged model directory and store HMAC-SHA256 in run tag."""
        key = self._get_signing_key()
        local_dir = Path(self.client.download_artifacts(run_id, artifact_path))
        sig = _compute_dir_hmac(local_dir, key)
        self.client.set_tag(run_id, "artifact_hmac_sha256", sig)

    def _verify_run_model(self, run_id: str, artifact_path: str = "model") -> None:
        """Verify run's artifact_hmac_sha256 tag before loading model."""
        key = self._get_signing_key()
        run = self.client.get_run(run_id)
        expected_sig = (run.data.tags or {}).get("artifact_hmac_sha256")
        if not expected_sig:
            raise UntrustedModelError(
                f"Run {run_id} is missing artifact_hmac_sha256 signature tag"
            )
        local_dir = Path(self.client.download_artifacts(run_id, artifact_path))
        actual_sig = _compute_dir_hmac(local_dir, key)
        if not hmac.compare_digest(actual_sig, expected_sig):
            raise UntrustedModelError(
                f"Run {run_id} failed artifact_hmac_sha256 verification"
            )
    
    def get_best_model(
        self,
        experiment_name: str,
        metric: str = "sharpe",
        ascending: bool = False,
        filter_string: str = "",
    ) -> tuple[Any, dict, dict]:
        """
        Get the best model from an experiment by metric.
        
        Args:
            experiment_name: Experiment name
            metric: Metric to optimize
            ascending: Sort order (False = higher is better)
            filter_string: Optional MLflow filter string
            
        Returns:
            Tuple of (model, params, metrics)
        """
        experiment = self.client.get_experiment_by_name(experiment_name)
        if experiment is None:
            raise ValueError(f"Experiment not found: {experiment_name}")
        
        order_by = [f"metrics.{metric} {'ASC' if ascending else 'DESC'}"]
        runs = self.client.search_runs(
            experiment.experiment_id,
            filter_string=filter_string,
            order_by=order_by,
            max_results=1,
            run_view_type=ViewType.ACTIVE_ONLY,
        )
        
        if not runs:
            raise ValueError(f"No runs found in experiment {experiment_name}")
        
        best_run = runs[0]
        self._verify_run_model(best_run.info.run_id, "model")
        model_uri = f"runs:/{best_run.info.run_id}/model"
        model = mlflow.sklearn.load_model(model_uri)
        
        return model, best_run.data.params, best_run.data.metrics
    
    def get_latest_model(
        self,
        model_name: str,
        stage: str = "Production",
    ) -> tuple[Any, str]:
        """
        Get latest model version by stage.
        
        Args:
            model_name: Registered model name
            stage: Stage to load from (Production, Staging, Archived, None)
            
        Returns:
            Tuple of (model, version)
        """
        versions = self.client.get_latest_versions(model_name, stages=[stage])
        if not versions:
            raise ValueError(f"No model versions found for {model_name} in stage {stage}")
        
        latest = versions[0]
        self._verify_run_model(latest.run_id, "model")
        model_uri = f"models:/{model_name}/{latest.version}"
        model = mlflow.sklearn.load_model(model_uri)
        
        return model, latest.version
    
    def promote_model(
        self,
        model_name: str,
        version: str | int,
        stage: str = "Production",
        archive_existing: bool = True,
    ) -> None:
        """
        Promote model version to stage.
        
        Args:
            model_name: Registered model name
            version: Model version
            stage: Target stage (Production, Staging, Archived)
            archive_existing: Archive existing versions in target stage
        """
        self.client.transition_model_version_stage(
            name=model_name,
            version=str(version),
            stage=stage,
            archive_existing_versions=archive_existing,
        )
        logger.info(f"Promoted {model_name} v{version} to {stage}")
    
    def list_model_versions(
        self,
        model_name: str,
    ) -> list[dict[str, Any]]:
        """List all versions of a registered model."""
        versions = self.client.search_model_versions(f"name='{model_name}'")
        return [
            {
                "version": v.version,
                "stage": v.current_stage,
                "run_id": v.run_id,
                "creation_time": v.creation_timestamp,
                "description": v.description,
            }
            for v in versions
        ]
    
    def load_model(
        self,
        model_uri: str,
    ) -> Any:
        """Load model from MLflow URI (runs:/, models:/, or local path)."""
        if model_uri.startswith("runs:/"):
            parts = model_uri[len("runs:/"):].split("/", 1)
            run_id = parts[0]
            artifact_path = parts[1] if len(parts) > 1 else "model"
            self._verify_run_model(run_id, artifact_path)
        elif model_uri.startswith("models:/"):
            parts = model_uri[len("models:/"):].split("/", 1)
            model_name = parts[0]
            version_or_stage = parts[1] if len(parts) > 1 else "Production"
            if version_or_stage.isdigit():
                mv = self.client.get_model_version(model_name, version_or_stage)
            else:
                versions = self.client.get_latest_versions(
                    model_name, stages=[version_or_stage]
                )
                if not versions:
                    raise UntrustedModelError(
                        f"No model version found for {model_name}/{version_or_stage}"
                    )
                mv = versions[0]
            self._verify_run_model(mv.run_id, "model")
        else:
            raise UntrustedModelError(
                f"Cannot verify signature for unsupported model URI: {model_uri}"
            )
        return mlflow.sklearn.load_model(model_uri)
    
    def search_runs(
        self,
        experiment_name: str,
        filter_string: str = "",
        order_by: list[str] | None = None,
        max_results: int = 100,
    ) -> pd.DataFrame:
        """
        Search runs in an experiment and return as DataFrame.
        
        Returns:
            DataFrame with columns: run_id, params.*, metrics.*, tags.*, start_time, end_time
        """
        experiment = self.client.get_experiment_by_name(experiment_name)
        if experiment is None:
            raise ValueError(f"Experiment not found: {experiment_name}")
        
        runs = self.client.search_runs(
            experiment.experiment_id,
            filter_string=filter_string,
            order_by=order_by,
            max_results=max_results,
            run_view_type=ViewType.ACTIVE_ONLY,
        )
        
        data = []
        for run in runs:
            row = {
                "run_id": run.info.run_id,
                "experiment_id": run.info.experiment_id,
                "start_time": run.info.start_time,
                "end_time": run.info.end_time,
                "status": run.info.status,
            }
            row.update({f"param_{k}": v for k, v in run.data.params.items()})
            row.update({f"metric_{k}": v for k, v in run.data.metrics.items()})
            row.update({f"tag_{k}": v for k, v in run.data.tags.items()})
            data.append(row)
        
        return pd.DataFrame(data)


class SignalModelRegistry(ModelRegistry):
    """
    Specialized registry for signal models with domain-specific helpers.
    """
    
    def log_heuristic_model(
        self,
        model: Any,
        curve: str,
        params: dict[str, Any],
        metrics: dict[str, float],
        artifacts: list[str] | None = None,
    ) -> str:
        """Log a heuristic signal model with standardized naming."""
        return self.log_signal_model(
            model=model,
            experiment_name="signal-models",
            run_name=f"heuristic-{curve}-{pd.Timestamp.now().strftime('%Y%m%d-%H%M%S')}",
            params={"curve": curve, **params},
            metrics=metrics,
            artifacts=artifacts,
            tags={"model_type": "heuristic", "curve": curve},
            model_name=f"signal-heuristic-{curve}",
        )
    
    def log_bayesian_model(
        self,
        model: Any,
        curve: str,
        params: dict[str, Any],
        metrics: dict[str, float],
        artifacts: list[str] | None = None,
    ) -> str:
        """Log a Bayesian signal model with standardized naming."""
        return self.log_signal_model(
            model=model,
            experiment_name="signal-models",
            run_name=f"bayesian-{curve}-{pd.Timestamp.now().strftime('%Y%m%d-%H%M%S')}",
            params={"curve": curve, **params},
            metrics=metrics,
            artifacts=artifacts,
            tags={"model_type": "bayesian", "curve": curve},
            model_name=f"signal-bayesian-{curve}",
        )
    
    def get_production_model(self, curve: str, model_type: str = "heuristic") -> tuple[Any, str]:
        """Get production model for a curve."""
        model_name = f"signal-{model_type}-{curve}"
        return self.get_latest_model(model_name, stage="Production")