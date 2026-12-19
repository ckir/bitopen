"""Tests for PortfolioService gRPC server."""

import grpc
import pytest
from grpc_health.v1 import health_pb2, health_pb2_grpc

from crypto_risk.v1 import portfolio_service_pb2, portfolio_service_pb2_grpc
from portfolio_optimizer.grpc_server import create_grpc_server
from portfolio_optimizer.hedge import HedgeOptimizer


@pytest.fixture
async def grpc_channel():
    """Start an ephemeral PortfolioService gRPC server and yield an aio channel."""
    server = grpc.aio.server()
    from grpc_health.v1 import health, health_pb2_grpc as h_grpc
    from portfolio_optimizer.grpc_server import PortfolioServiceServicer

    portfolio_service_pb2_grpc.add_PortfolioServiceServicer_to_server(
        PortfolioServiceServicer(), server
    )
    health_servicer = health.HealthServicer()
    h_grpc.add_HealthServicer_to_server(health_servicer, server)
    health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    health_servicer.set(
        "crypto_risk.v1.PortfolioService",
        health_pb2.HealthCheckResponse.SERVING,
    )
    port = server.add_insecure_port("[::]:0")
    await server.start()
    async with grpc.aio.insecure_channel(f"localhost:{port}") as channel:
        yield channel
    await server.stop(grace=0)


@pytest.mark.asyncio
async def test_optimize_round_trip(grpc_channel):
    """Optimize returns valid portfolio weights summing to 1."""
    stub = portfolio_service_pb2_grpc.PortfolioServiceStub(grpc_channel)
    response = await stub.Optimize(
        portfolio_service_pb2.OptimizeRequest(
            symbols=["BTC", "ETH", "SOL"],
            max_weight=0.5,
        )
    )
    assert len(response.positions) == 3
    total_weight = sum(p.weight for p in response.positions)
    assert total_weight == pytest.approx(1.0, abs=1e-4)
    assert response.expected_portfolio_return > 0


@pytest.mark.asyncio
async def test_optimize_infeasible_returns_failed_precondition(grpc_channel):
    """Infeasible constraints map to FAILED_PRECONDITION."""
    stub = portfolio_service_pb2_grpc.PortfolioServiceStub(grpc_channel)
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await stub.Optimize(
            portfolio_service_pb2.OptimizeRequest(
                symbols=["BTC", "ETH"],
                max_weight=0.1,  # 2 * 0.1 < 1.0 -> infeasible
            )
        )
    assert exc_info.value.code() == grpc.StatusCode.FAILED_PRECONDITION


@pytest.mark.asyncio
async def test_compute_hedge_and_cost_bps(grpc_channel):
    """ComputeHedge returns trades/residual_beta and HedgeOptimizer reports cost_bps."""
    stub = portfolio_service_pb2_grpc.PortfolioServiceStub(grpc_channel)
    response = await stub.ComputeHedge(
        portfolio_service_pb2.ComputeHedgeRequest(
            current_positions=[
                portfolio_service_pb2.AssetPosition(symbol="BTC", weight=0.6),
                portfolio_service_pb2.AssetPosition(symbol="ETH", weight=0.4),
            ],
            target_beta=0.05,
        )
    )
    assert len(response.trades) == 2
    assert response.residual_beta >= 0.0

    hedge = HedgeOptimizer().compute_hedge(
        portfolio_value=1_000_000.0,
        portfolio_beta=0.2,
        break_prob_1y=0.05,
        max_hedge_cost_bps=200.0,
    )
    assert hedge.cost_bps >= 0.0


@pytest.mark.asyncio
async def test_health_check_serving(grpc_channel):
    """Health check reports SERVING."""
    health_stub = health_pb2_grpc.HealthStub(grpc_channel)
    resp = await health_stub.Check(
        health_pb2.HealthCheckRequest(service="crypto_risk.v1.PortfolioService")
    )
    assert resp.status == health_pb2.HealthCheckResponse.SERVING
