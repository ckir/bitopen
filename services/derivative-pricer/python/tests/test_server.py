"""Tests for the PricingService async gRPC server."""

import asyncio
from typing import AsyncIterator

import grpc
import pytest
import pytest_asyncio
from grpc_health.v1 import health_pb2, health_pb2_grpc

from crypto_risk.v1 import pricing_service_pb2, pricing_service_pb2_grpc
from derivative_pricer.server import create_server


@pytest_asyncio.fixture
async def grpc_channel() -> AsyncIterator[grpc.aio.Channel]:
    server, port = await create_server(port=0, metrics_port=None)
    await server.start()
    channel = grpc.aio.insecure_channel(f"localhost:{port}")
    try:
        yield channel
    finally:
        await channel.close()
        await server.stop(grace=0)


@pytest.mark.asyncio
async def test_health_serving(grpc_channel: grpc.aio.Channel) -> None:
    stub = health_pb2_grpc.HealthStub(grpc_channel)
    resp = await stub.Check(health_pb2.HealthCheckRequest(service=""))
    assert resp.status == health_pb2.HealthCheckResponse.SERVING

    svc_resp = await stub.Check(
        health_pb2.HealthCheckRequest(service="crypto_risk.v1.PricingService")
    )
    assert svc_resp.status == health_pb2.HealthCheckResponse.SERVING


@pytest.mark.asyncio
async def test_price_digital_option(grpc_channel: grpc.aio.Channel) -> None:
    stub = pricing_service_pb2_grpc.PricingServiceStub(grpc_channel)
    resp = await stub.PriceDigitalOption(
        pricing_service_pb2.PriceDigitalOptionRequest(
            notional=1_000_000.0,
            horizon_years=2.0,
            risk_free_rate=0.05,
            hazard_rate=0.10,
        )
    )
    assert resp.price > 0.0
    assert resp.expected_payoff > 0.0
    assert resp.delta != 0.0


@pytest.mark.asyncio
async def test_price_cat_bond(grpc_channel: grpc.aio.Channel) -> None:
    stub = pricing_service_pb2_grpc.PricingServiceStub(grpc_channel)
    resp = await stub.PriceCatBond(
        pricing_service_pb2.PriceCatBondRequest(
            principal=100.0,
            coupon_rate=0.08,
            maturity_years=3.0,
            risk_free_rate=0.04,
            hazard_rate=0.05,
        )
    )
    assert 0.0 < resp.price < 150.0
    assert resp.expected_loss >= 0.0
    assert resp.yield_to_maturity > 0.0


@pytest.mark.asyncio
async def test_price_variance_swap(grpc_channel: grpc.aio.Channel) -> None:
    stub = pricing_service_pb2_grpc.PricingServiceStub(grpc_channel)
    resp = await stub.PriceVarianceSwap(
        pricing_service_pb2.PriceVarianceSwapRequest(
            notional=10_000.0,
            strike_variance=0.04,
            horizon_years=1.0,
        )
    )
    assert resp.fair_strike > 0.0
    assert isinstance(resp.mark_to_market, float)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rpc_call",
    [
        lambda stub: stub.PriceDigitalOption(
            pricing_service_pb2.PriceDigitalOptionRequest(
                notional=-100.0,
                horizon_years=1.0,
                risk_free_rate=0.05,
                hazard_rate=0.10,
            )
        ),
        lambda stub: stub.PriceDigitalOption(
            pricing_service_pb2.PriceDigitalOptionRequest(
                notional=100.0,
                horizon_years=1.0,
                risk_free_rate=0.05,
                hazard_rate=1.5,
            )
        ),
        lambda stub: stub.PriceCatBond(
            pricing_service_pb2.PriceCatBondRequest(
                principal=0.0,
                coupon_rate=0.05,
                maturity_years=2.0,
                risk_free_rate=0.04,
                hazard_rate=0.05,
            )
        ),
        lambda stub: stub.PriceVarianceSwap(
            pricing_service_pb2.PriceVarianceSwapRequest(
                notional=1000.0,
                strike_variance=0.04,
                horizon_years=-1.0,
            )
        ),
    ],
)
async def test_invalid_inputs_return_invalid_argument(
    grpc_channel: grpc.aio.Channel, rpc_call
) -> None:
    stub = pricing_service_pb2_grpc.PricingServiceStub(grpc_channel)
    with pytest.raises(grpc.aio.AioRpcError) as exc_info:
        await rpc_call(stub)
    assert exc_info.value.code() == grpc.StatusCode.INVALID_ARGUMENT


@pytest.mark.asyncio
async def test_concurrent_requests(grpc_channel: grpc.aio.Channel) -> None:
    stub = pricing_service_pb2_grpc.PricingServiceStub(grpc_channel)
    tasks = [
        stub.PriceDigitalOption(
            pricing_service_pb2.PriceDigitalOptionRequest(
                notional=100_000.0,
                horizon_years=1.0,
                risk_free_rate=0.05,
                hazard_rate=0.10,
            )
        ),
        stub.PriceCatBond(
            pricing_service_pb2.PriceCatBondRequest(
                principal=100.0,
                coupon_rate=0.06,
                maturity_years=2.0,
                risk_free_rate=0.04,
                hazard_rate=0.05,
            )
        ),
        stub.PriceVarianceSwap(
            pricing_service_pb2.PriceVarianceSwapRequest(
                notional=5_000.0,
                strike_variance=0.04,
                horizon_years=1.0,
            )
        ),
    ]
    digital, bond, swap = await asyncio.gather(*tasks)
    assert digital.price > 0.0
    assert bond.price > 0.0
    assert swap.fair_strike > 0.0
