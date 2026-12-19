"""gRPC server for BacktestService and grpc_health.v1."""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
import uuid

from google.protobuf.timestamp_pb2 import Timestamp
import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
import structlog

from crypto_risk.v1 import backtest_service_pb2, backtest_service_pb2_grpc

from .config import BacktestConfig, settings
from .engine import BacktestEngine
from .store import BacktestResultStore
from .strategies import (
    CombinedStrategy,
    EventDrivenMomentumStrategy,
    MigrationArbitrageStrategy,
    Strategy,
    TailHedgingStrategy,
)

logger = structlog.get_logger()

DEFAULT_GRPC_PORT = 50051


def _build_strategy(strategy_name: str, parameters: Dict[str, str]) -> Strategy:
    """Instantiate a strategy from gRPC request name and string parameters."""
    normalized = (strategy_name or "EventDrivenMomentumStrategy").strip()
    if normalized in ("EventDrivenMomentum", "EventDrivenMomentumStrategy"):
        return EventDrivenMomentumStrategy(
            entry_threshold=float(parameters.get("entry_threshold", 0.3)),
            exit_threshold=float(parameters.get("exit_threshold", 0.1)),
            position_size=float(parameters.get("position_size", 0.1)),
        )
    if normalized in ("MigrationArbitrage", "MigrationArbitrageStrategy"):
        return MigrationArbitrageStrategy(
            nist_milestone_weight=float(parameters.get("nist_milestone_weight", 0.1)),
            min_confidence=float(parameters.get("min_confidence", 0.7)),
        )
    if normalized in ("TailHedging", "TailHedgingStrategy"):
        return TailHedgingStrategy(
            hedge_ratio=float(parameters.get("hedge_ratio", 0.5)),
            rebalance_threshold=float(parameters.get("rebalance_threshold", 0.01)),
        )
    if normalized in ("Combined", "CombinedStrategy"):
        return CombinedStrategy(
            strategies=[
                EventDrivenMomentumStrategy(entry_threshold=0.3, exit_threshold=0.1, position_size=0.1),
                MigrationArbitrageStrategy(nist_milestone_weight=0.1, min_confidence=0.7),
                TailHedgingStrategy(hedge_ratio=0.5, rebalance_threshold=0.01),
            ]
        )
    raise ValueError(f"Unknown strategy: {strategy_name}")


def _to_datetime(ts: Timestamp, default: datetime) -> datetime:
    if ts and (ts.seconds or ts.nanos):
        return ts.ToDatetime().replace(tzinfo=None)
    return default


class BacktestServiceServicer(backtest_service_pb2_grpc.BacktestServiceServicer):
    """gRPC servicer implementing crypto_risk.v1.BacktestService."""

    def __init__(
        self,
        config: Optional[BacktestConfig] = None,
        store: Optional[BacktestResultStore] = None,
        max_workers: int = 4,
    ):
        self.config = config or BacktestConfig(
            initial_cash=1_000_000,
            timescaledb_url=settings.timescaledb_url,
            market_data_grpc=f"{settings.market_data_grpc_host}:{settings.market_data_grpc_port}",
        )
        self.store = store or BacktestResultStore(
            minio_endpoint=settings.minio_endpoint,
            minio_access_key=settings.minio_access_key,
            minio_secret_key=settings.minio_secret_key,
            minio_bucket=settings.minio_bucket,
        )
        self._semaphore = asyncio.Semaphore(max_workers)
        self._tasks: set[asyncio.Task[Any]] = set()

    async def RunBacktest(
        self,
        request: backtest_service_pb2.RunBacktestRequest,
        context: grpc.aio.ServicerContext,
    ) -> backtest_service_pb2.RunBacktestResponse:
        job_id = str(uuid.uuid4())
        metadata = dict(context.invocation_metadata() or [])
        created_by = str(metadata.get("x-user-id") or metadata.get("created_by") or "system")
        self.store.create_job(job_id, created_by=created_by)

        task = asyncio.create_task(self._execute_backtest(job_id, request))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

        return backtest_service_pb2.RunBacktestResponse(
            backtest_id=job_id,
            status="RUNNING",
        )

    async def _execute_backtest(
        self,
        job_id: str,
        request: backtest_service_pb2.RunBacktestRequest,
    ) -> None:
        async with self._semaphore:
            try:
                now = datetime.utcnow()
                start = _to_datetime(request.start_time, now - timedelta(days=365))
                end = _to_datetime(request.end_time, now)
                initial_cash = request.initial_capital if request.initial_capital > 0 else self.config.initial_cash

                run_config = BacktestConfig(
                    initial_cash=initial_cash,
                    commission_bps=self.config.commission_bps,
                    options_commission_bps=self.config.options_commission_bps,
                    slippage_bps=self.config.slippage_bps,
                    max_position_size=self.config.max_position_size,
                    lookback_days=self.config.lookback_days,
                    risk_free_rate=self.config.risk_free_rate,
                    timescaledb_url=self.config.timescaledb_url,
                    market_data_grpc=self.config.market_data_grpc,
                    output_bucket=self.config.output_bucket,
                )
                strategy = _build_strategy(request.strategy_name, dict(request.parameters))
                engine = BacktestEngine(run_config)

                result = await asyncio.to_thread(engine.run, strategy, start, end)
                metrics = {
                    "total_return": float(result.total_return),
                    "annualized_return": float(result.annualized_return),
                    "sharpe_ratio": float(result.sharpe),
                    "max_drawdown": float(result.max_drawdown),
                    "total_trades": int(len(result.trades)),
                }
                self.store.complete_job(job_id, metrics=metrics, equity_curve=result.equity_curve)
            except Exception as exc:
                logger.error("Backtest job failed", job_id=job_id, error=str(exc))
                self.store.fail_job(job_id, str(exc))

    async def GetBacktestResult(
        self,
        request: backtest_service_pb2.GetBacktestResultRequest,
        context: grpc.aio.ServicerContext,
    ) -> backtest_service_pb2.GetBacktestResultResponse:
        record = self.store.get_job(request.backtest_id)
        if record is None:
            await context.abort(grpc.StatusCode.NOT_FOUND, f"Backtest job {request.backtest_id} not found")

        metrics_msg = None
        if record.metrics:
            metrics_msg = backtest_service_pb2.BacktestMetrics(
                total_return=record.metrics.get("total_return", 0.0),
                annualized_return=record.metrics.get("annualized_return", 0.0),
                sharpe_ratio=record.metrics.get("sharpe_ratio", 0.0),
                max_drawdown=record.metrics.get("max_drawdown", 0.0),
                total_trades=record.metrics.get("total_trades", 0),
            )

        completed_ts = None
        if record.completed_at is not None:
            completed_ts = Timestamp()
            completed_ts.FromDatetime(
                record.completed_at.astimezone(timezone.utc).replace(tzinfo=None)
                if record.completed_at.tzinfo
                else record.completed_at
            )

        return backtest_service_pb2.GetBacktestResultResponse(
            backtest_id=record.job_id,
            status=record.status,
            metrics=metrics_msg,
            completed_at=completed_ts,
        )


async def create_grpc_server(
    port: int = DEFAULT_GRPC_PORT,
    servicer: Optional[BacktestServiceServicer] = None,
) -> tuple[grpc.aio.Server, int]:
    """Create and configure the asyncio gRPC server with BacktestService and health check."""
    server = grpc.aio.server()
    backtest_service_pb2_grpc.add_BacktestServiceServicer_to_server(
        servicer or BacktestServiceServicer(),
        server,
    )
    health_servicer = health.aio.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    await health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    await health_servicer.set("crypto_risk.v1.BacktestService", health_pb2.HealthCheckResponse.SERVING)
    bound_port = server.add_insecure_port(f"[::]:{port}")
    return server, bound_port
