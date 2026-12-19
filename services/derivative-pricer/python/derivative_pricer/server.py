"""Async gRPC server for PricingService."""

from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from typing import Callable, TypeVar

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from prometheus_client import Counter, Histogram, start_http_server

from crypto_risk.v1 import pricing_service_pb2, pricing_service_pb2_grpc
from derivative_pricer import (
    greeks_digital_break_option,
    price_cat_bond,
    price_digital_break_option,
    price_variance_swap,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

REQUEST_COUNT = Counter(
    "pricing_requests_total",
    "Total pricing RPC requests",
    ["method", "status"],
)
REQUEST_LATENCY = Histogram(
    "pricing_request_duration_seconds",
    "Pricing RPC latency in seconds",
    ["method"],
)


class PricingServiceServicer(pricing_service_pb2_grpc.PricingServiceServicer):
    """gRPC servicer implementing crypto_risk.v1.PricingService."""

    async def _run_priced(
        self,
        method: str,
        context: grpc.aio.ServicerContext,
        fn: Callable[[], T],
    ) -> T:
        start = time.perf_counter()
        try:
            result = await asyncio.to_thread(fn)
            REQUEST_COUNT.labels(method=method, status="ok").inc()
            return result
        except ValueError as exc:
            REQUEST_COUNT.labels(method=method, status="invalid_argument").inc()
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))
            raise  # unreachable, satisfies type checker
        finally:
            REQUEST_LATENCY.labels(method=method).observe(time.perf_counter() - start)

    async def PriceDigitalOption(
        self,
        request: pricing_service_pb2.PriceDigitalOptionRequest,
        context: grpc.aio.ServicerContext,
    ) -> pricing_service_pb2.PriceDigitalOptionResponse:
        def _compute() -> pricing_service_pb2.PriceDigitalOptionResponse:
            price = price_digital_break_option(
                notional=request.notional,
                expiry=request.horizon_years,
                break_prob_1y=request.hazard_rate,
                risk_free_rate=request.risk_free_rate,
            )
            greeks = greeks_digital_break_option(
                notional=request.notional,
                expiry=request.horizon_years,
                break_prob_1y=request.hazard_rate,
                risk_free_rate=request.risk_free_rate,
            )
            expected_payoff = price * math.exp(request.risk_free_rate * request.horizon_years)
            return pricing_service_pb2.PriceDigitalOptionResponse(
                price=price,
                delta=greeks["delta"],
                expected_payoff=expected_payoff,
            )

        return await self._run_priced("PriceDigitalOption", context, _compute)

    async def PriceCatBond(
        self,
        request: pricing_service_pb2.PriceCatBondRequest,
        context: grpc.aio.ServicerContext,
    ) -> pricing_service_pb2.PriceCatBondResponse:
        def _compute() -> pricing_service_pb2.PriceCatBondResponse:
            price = price_cat_bond(
                principal=request.principal,
                coupon=request.coupon_rate,
                maturity=request.maturity_years,
                break_prob_1y=request.hazard_rate,
                recovery_rate=0.0,
                risk_free_rate=request.risk_free_rate,
            )
            expected_loss = max(0.0, request.principal - price)
            ytm = (
                request.coupon_rate
                + (request.principal - price) / (request.principal * request.maturity_years)
                if request.principal > 0 and request.maturity_years > 0
                else 0.0
            )
            return pricing_service_pb2.PriceCatBondResponse(
                price=price,
                yield_to_maturity=ytm,
                expected_loss=expected_loss,
            )

        return await self._run_priced("PriceCatBond", context, _compute)

    async def PriceVarianceSwap(
        self,
        request: pricing_service_pb2.PriceVarianceSwapRequest,
        context: grpc.aio.ServicerContext,
    ) -> pricing_service_pb2.PriceVarianceSwapResponse:
        def _compute() -> pricing_service_pb2.PriceVarianceSwapResponse:
            mtm = price_variance_swap(
                strike=request.strike_variance,
                notional=request.notional,
                maturity=request.horizon_years,
            )
            fair_strike = (
                request.strike_variance + (mtm / request.notional)
                if request.notional != 0
                else request.strike_variance
            )
            return pricing_service_pb2.PriceVarianceSwapResponse(
                fair_strike=fair_strike,
                mark_to_market=mtm,
            )

        return await self._run_priced("PriceVarianceSwap", context, _compute)


async def create_server(
    port: int = 50051,
    metrics_port: int | None = 9090,
) -> tuple[grpc.aio.Server, int]:
    """Create and configure the gRPC server, returning (server, bound_port)."""
    if metrics_port is not None:
        start_http_server(metrics_port)

    server = grpc.aio.server()
    pricing_service_pb2_grpc.add_PricingServiceServicer_to_server(
        PricingServiceServicer(), server
    )

    health_servicer = health.aio.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    await health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    await health_servicer.set(
        "crypto_risk.v1.PricingService", health_pb2.HealthCheckResponse.SERVING
    )

    bound_port = server.add_insecure_port(f"[::]:{port}")
    return server, bound_port


async def serve(port: int = 50051, metrics_port: int = 9090) -> None:
    """Start the gRPC server and block until termination."""
    logging.basicConfig(level=logging.INFO)
    server, bound_port = await create_server(port=port, metrics_port=metrics_port)
    await server.start()
    logger.info("PricingService listening on :%d (metrics on :%d)", bound_port, metrics_port)
    await server.wait_for_termination()


if __name__ == "__main__":
    grpc_port = int(os.environ.get("GRPC_PORT", "50051"))
    prom_port = int(os.environ.get("METRICS_PORT", "9090"))
    asyncio.run(serve(port=grpc_port, metrics_port=prom_port))
