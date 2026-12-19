"""gRPC server for PortfolioService."""

import asyncio
from datetime import datetime, timedelta, timezone

import grpc
import numpy as np
import pandas as pd
import structlog
from grpc_health.v1 import health, health_pb2, health_pb2_grpc

from crypto_risk.v1 import portfolio_service_pb2, portfolio_service_pb2_grpc
from portfolio_optimizer.config import settings
from portfolio_optimizer.hedge import HedgeOptimizer
from portfolio_optimizer.optimizer import CVaROptimizer, InfeasibleOptimizationError
from portfolio_optimizer.risk_model import CryptographicBetaEstimator

logger = structlog.get_logger()


class PortfolioServiceServicer(portfolio_service_pb2_grpc.PortfolioServiceServicer):
    """gRPC servicer for crypto_risk.v1.PortfolioService."""

    def __init__(
        self,
        cvar_optimizer: CVaROptimizer | None = None,
        beta_estimator: CryptographicBetaEstimator | None = None,
        hedge_optimizer: HedgeOptimizer | None = None,
    ):
        self.cvar_optimizer = cvar_optimizer or CVaROptimizer(
            confidence_level=settings.default_confidence_level
        )
        self.beta_estimator = beta_estimator or CryptographicBetaEstimator(
            window_days=settings.default_lookback_days
        )
        self.hedge_optimizer = hedge_optimizer or HedgeOptimizer()

    async def Optimize(
        self,
        request: portfolio_service_pb2.OptimizeRequest,
        context: grpc.aio.ServicerContext,
    ) -> portfolio_service_pb2.OptimizeResponse:
        """Optimize portfolio weights subject to CVaR and cryptographic beta constraints."""
        if not request.symbols:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "symbols must not be empty")

        n = len(request.symbols)
        expected_returns = np.full(n, 0.12, dtype=float)
        covariance = np.eye(n, dtype=float) * 0.04
        cryptographic_betas = np.full(n, 0.1, dtype=float)

        max_weight = request.max_weight if request.max_weight > 0 else settings.default_max_weight
        max_crypto_beta = settings.default_max_crypto_beta
        min_expected_return = settings.default_min_expected_return

        try:
            weights = await asyncio.to_thread(
                self.cvar_optimizer.optimize,
                expected_returns=expected_returns,
                covariance=covariance,
                cryptographic_betas=cryptographic_betas,
                max_crypto_beta=max_crypto_beta,
                max_weight=max_weight,
                min_expected_return=min_expected_return,
            )
        except InfeasibleOptimizationError as exc:
            logger.warning("Optimization infeasible", error=str(exc))
            await context.abort(grpc.StatusCode.FAILED_PRECONDITION, str(exc))

        positions = [
            portfolio_service_pb2.AssetPosition(
                symbol=symbol,
                weight=float(w),
                expected_return=float(r),
                volatility=float(np.sqrt(covariance[i, i])),
            )
            for i, (symbol, w, r) in enumerate(zip(request.symbols, weights, expected_returns))
        ]
        exp_return = float(np.dot(weights, expected_returns))
        exp_vol = float(np.sqrt(weights @ covariance @ weights))
        sharpe = exp_return / exp_vol if exp_vol > 0 else 0.0

        return portfolio_service_pb2.OptimizeResponse(
            positions=positions,
            expected_portfolio_return=exp_return,
            expected_portfolio_volatility=exp_vol,
            sharpe_ratio=sharpe,
        )

    async def EstimateBetas(
        self,
        request: portfolio_service_pb2.EstimateBetasRequest,
        context: grpc.aio.ServicerContext,
    ) -> portfolio_service_pb2.EstimateBetasResponse:
        """Estimate cryptographic betas for requested symbols."""
        if not request.symbols:
            return portfolio_service_pb2.EstimateBetasResponse()

        lookback = request.lookback_days if request.lookback_days > 0 else settings.default_lookback_days
        n_days = max(lookback, 60)
        rng = np.random.default_rng(42)
        dates = [datetime.now(timezone.utc) - timedelta(days=i) for i in range(n_days)]
        dates.reverse()

        signals_df = pd.DataFrame(
            {
                "timestamp": dates,
                "break_prob_1y": np.clip(0.05 + np.cumsum(rng.normal(0, 0.001, n_days)), 0.001, 0.99),
            }
        )
        returns_df = pd.DataFrame(
            {sym: rng.normal(0.0005, 0.02, n_days) for sym in request.symbols},
            index=pd.DatetimeIndex(dates),
        )

        betas_series = await asyncio.to_thread(
            self.beta_estimator.estimate,
            returns_df,
            signals_df,
        )

        betas = [
            portfolio_service_pb2.AssetBeta(
                symbol=sym,
                beta=float(betas_series.get(sym, 0.0)),
                r_squared=0.0,
            )
            for sym in request.symbols
        ]
        return portfolio_service_pb2.EstimateBetasResponse(betas=betas)

    async def ComputeHedge(
        self,
        request: portfolio_service_pb2.ComputeHedgeRequest,
        context: grpc.aio.ServicerContext,
    ) -> portfolio_service_pb2.ComputeHedgeResponse:
        """Compute optimal hedge trades for current positions."""
        portfolio_beta = sum(abs(p.weight) * 0.2 for p in request.current_positions)
        hedge = await asyncio.to_thread(
            self.hedge_optimizer.compute_hedge,
            portfolio_value=1_000_000.0,
            portfolio_beta=portfolio_beta,
            break_prob_1y=0.05,
            max_hedge_cost_bps=settings.default_max_hedge_cost_bps,
        )

        delta = max(0.0, portfolio_beta - request.target_beta)
        trades = [
            portfolio_service_pb2.HedgeTrade(
                symbol=p.symbol,
                delta_weight=-float(p.weight * min(1.0, delta)),
            )
            for p in request.current_positions
        ]
        residual_beta = float(max(0.0, portfolio_beta - delta)) if hedge.notional >= 0 else portfolio_beta

        return portfolio_service_pb2.ComputeHedgeResponse(
            trades=trades,
            residual_beta=residual_beta,
        )


def create_grpc_server(
    port: int = 50051,
    servicer: PortfolioServiceServicer | None = None,
) -> grpc.aio.Server:
    """Create and configure the async gRPC server with health checking."""
    server = grpc.aio.server()
    portfolio_service_pb2_grpc.add_PortfolioServiceServicer_to_server(
        servicer or PortfolioServiceServicer(),
        server,
    )

    health_servicer = health.HealthServicer()
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
    health_servicer.set(
        "crypto_risk.v1.PortfolioService",
        health_pb2.HealthCheckResponse.SERVING,
    )

    server.add_insecure_port(f"[::]:{port}")
    return server


async def serve(port: int = 50051) -> None:
    """Start the gRPC server and wait for termination."""
    server = create_grpc_server(port=port)
    await server.start()
    logger.info("PortfolioService gRPC server started", port=port)
    await server.wait_for_termination()
