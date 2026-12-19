"""Portfolio Optimizer Service - Main entry point."""

import asyncio
import structlog
from prometheus_client import start_http_server, Counter, Histogram, Gauge

from portfolio_optimizer.config import settings
from portfolio_optimizer.optimizer import CVaROptimizer, InfeasibleOptimizationError
from portfolio_optimizer.risk_model import CryptographicRiskModel, CryptographicBetaEstimator
from portfolio_optimizer.hedge import HedgeOptimizer, HedgeRecommendation

logger = structlog.get_logger()

# Prometheus metrics
OPTIMIZATION_REQUESTS = Counter(
    'portfolio_optimizer_requests_total',
    'Total optimization requests',
    ['status']
)
OPTIMIZATION_LATENCY = Histogram(
    'portfolio_optimizer_latency_seconds',
    'Optimization latency in seconds'
)
PORTFOLIO_BETA = Gauge(
    'portfolio_optimizer_portfolio_beta',
    'Current portfolio cryptographic beta'
)
HEDGE_COST_BPS = Gauge(
    'portfolio_optimizer_hedge_cost_bps',
    'Current hedge cost in basis points',
    ['instrument']
)


class PortfolioOptimizerService:
    """Main portfolio optimizer service."""
    
    def __init__(self):
        self.cvar_optimizer = CVaROptimizer(
            confidence_level=settings.default_confidence_level
        )
        self.risk_model = CryptographicRiskModel(
            lookback_days=settings.default_lookback_days
        )
        self.beta_estimator = CryptographicBetaEstimator(
            window_days=settings.default_lookback_days
        )
        self.hedge_optimizer = HedgeOptimizer()
    
    async def optimize_portfolio(
        self,
        expected_returns: list[float],
        covariance: list[list[float]],
        cryptographic_betas: list[float],
        max_crypto_beta: float = None,
        max_weight: float = None,
        min_expected_return: float = None,
    ) -> dict:
        """Optimize portfolio with CVaR and cryptographic beta constraint."""
        max_crypto_beta = settings.default_max_crypto_beta if max_crypto_beta is None else max_crypto_beta
        max_weight = settings.default_max_weight if max_weight is None else max_weight
        min_expected_return = settings.default_min_expected_return if min_expected_return is None else min_expected_return
        
        with OPTIMIZATION_LATENCY.time():
            try:
                weights = self.cvar_optimizer.optimize(
                    expected_returns=expected_returns,
                    covariance=covariance,
                    cryptographic_betas=cryptographic_betas,
                    max_crypto_beta=max_crypto_beta,
                    max_weight=max_weight,
                    min_expected_return=min_expected_return,
                )
                
                portfolio_beta = float(sum(w * b for w, b in zip(weights, cryptographic_betas)))
                PORTFOLIO_BETA.set(portfolio_beta)
                
                OPTIMIZATION_REQUESTS.labels(status='success').inc()
                
                return {
                    "weights": weights.tolist(),
                    "portfolio_beta": portfolio_beta,
                    "expected_return": float(sum(w * r for w, r in zip(weights, expected_returns))),
                    "status": "success",
                }
            
            except InfeasibleOptimizationError as e:
                OPTIMIZATION_REQUESTS.labels(status='infeasible').inc()
                logger.error("Optimization infeasible", error=str(e))
                return {
                    "weights": None,
                    "error": str(e),
                    "status": "infeasible",
                }
            except Exception as e:
                OPTIMIZATION_REQUESTS.labels(status='error').inc()
                logger.error("Optimization error", error=str(e))
                return {
                    "weights": None,
                    "error": str(e),
                    "status": "error",
                }
    
    async def estimate_betas(
        self,
        returns: dict,
        signals: list[dict],
    ) -> dict:
        """Estimate cryptographic betas for assets."""
        # Convert to DataFrames
        import pandas as pd
        returns_df = pd.DataFrame(returns)
        signals_df = pd.DataFrame(signals)
        
        betas = self.beta_estimator.estimate(returns_df, signals_df)
        
        return betas.to_dict()
    
    async def compute_hedge(
        self,
        portfolio_value: float,
        portfolio_beta: float,
        break_prob_1y: float,
        max_hedge_cost_bps: float = None,
    ) -> dict:
        """Compute optimal hedge for cryptographic risk."""
        max_hedge_cost_bps = settings.default_max_hedge_cost_bps if max_hedge_cost_bps is None else max_hedge_cost_bps
        
        hedge = self.hedge_optimizer.compute_hedge(
            portfolio_value=portfolio_value,
            portfolio_beta=portfolio_beta,
            break_prob_1y=break_prob_1y,
            max_hedge_cost_bps=max_hedge_cost_bps,
        )
        
        HEDGE_COST_BPS.labels(instrument=hedge.instrument).set(hedge.cost_bps)
        
        return {
            "instrument": hedge.instrument,
            "notional": hedge.notional,
            "cost_bps": hedge.cost_bps,
            "expiry": hedge.expiry,
            "strikes": hedge.strikes,
            "details": hedge.details,
        }
    
    async def run_periodic_optimization(self):
        """Run periodic portfolio optimization."""
        logger.info("Starting periodic optimization runner")
        while True:
            try:
                # In production, this would fetch current signals, positions, and market data
                # For now, just log that we're running
                logger.info("Periodic optimization tick")
                await asyncio.sleep(3600)  # Run hourly
            except Exception as e:
                logger.error("Periodic optimization error", error=str(e))
                await asyncio.sleep(60)


async def main():
    """Main entry point."""
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            structlog.processors.JSONRenderer(),
        ]
    )
    
    # Start Prometheus metrics server
    start_http_server(settings.metrics_port)
    logger.info("Prometheus metrics server started", port=settings.metrics_port)
    
    service = PortfolioOptimizerService()
    
    # Run periodic optimization
    await service.run_periodic_optimization()


if __name__ == "__main__":
    asyncio.run(main())