"""Tests for BacktestService gRPC server lifecycle and health check."""

import asyncio
from datetime import datetime

from google.protobuf.timestamp_pb2 import Timestamp
import grpc
from grpc_health.v1 import health_pb2, health_pb2_grpc
import pytest

from crypto_risk.v1 import backtest_service_pb2, backtest_service_pb2_grpc

from backtest_engine.grpc_server import BacktestServiceServicer, create_grpc_server
from backtest_engine.store import BacktestResultStore


def _ts(dt: datetime) -> Timestamp:
    ts = Timestamp()
    ts.FromDatetime(dt)
    return ts


@pytest.mark.asyncio
async def test_run_backtest_and_get_result_lifecycle() -> None:
    store = BacktestResultStore(minio_endpoint=None)
    servicer = BacktestServiceServicer(store=store, max_workers=2)
    server, port = await create_grpc_server(port=0, servicer=servicer)
    await server.start()

    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
            stub = backtest_service_pb2_grpc.BacktestServiceStub(channel)
            health_stub = health_pb2_grpc.HealthStub(channel)

            # Health check is SERVING
            health_resp = await health_stub.Check(
                health_pb2.HealthCheckRequest(service="crypto_risk.v1.BacktestService")
            )
            assert health_resp.status == health_pb2.HealthCheckResponse.SERVING

            # Start backtest
            run_resp = await stub.RunBacktest(
                backtest_service_pb2.RunBacktestRequest(
                    symbols=["BTC-USD"],
                    start_time=_ts(datetime(2026, 1, 1)),
                    end_time=_ts(datetime(2026, 12, 31)),
                    initial_capital=1_000_000.0,
                    strategy_name="EventDrivenMomentumStrategy",
                    parameters={"entry_threshold": "0.3", "exit_threshold": "0.1", "position_size": "0.1"},
                ),
                metadata=(("x-user-id", "alice"),),
            )
            assert run_resp.backtest_id
            assert run_resp.status == "RUNNING"

            # Poll until SUCCEEDED
            result_resp = None
            for _ in range(50):
                result_resp = await stub.GetBacktestResult(
                    backtest_service_pb2.GetBacktestResultRequest(backtest_id=run_resp.backtest_id)
                )
                if result_resp.status in ("SUCCEEDED", "FAILED"):
                    break
                await asyncio.sleep(0.05)

            assert result_resp is not None
            assert result_resp.status == "SUCCEEDED"
            assert result_resp.backtest_id == run_resp.backtest_id
            assert result_resp.HasField("metrics")
            assert result_resp.HasField("completed_at")

            record = store.get_job(run_resp.backtest_id)
            assert record is not None
            assert record.created_by == "alice"
            assert record.status == "SUCCEEDED"
    finally:
        await server.stop(grace=0)


@pytest.mark.asyncio
async def test_get_backtest_result_not_found() -> None:
    servicer = BacktestServiceServicer(store=BacktestResultStore(minio_endpoint=None))
    server, port = await create_grpc_server(port=0, servicer=servicer)
    await server.start()

    try:
        async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
            stub = backtest_service_pb2_grpc.BacktestServiceStub(channel)
            with pytest.raises(grpc.aio.AioRpcError) as exc_info:
                await stub.GetBacktestResult(
                    backtest_service_pb2.GetBacktestResultRequest(backtest_id="non-existent-id")
                )
            assert exc_info.value.code() == grpc.StatusCode.NOT_FOUND
    finally:
        await server.stop(grace=0)
