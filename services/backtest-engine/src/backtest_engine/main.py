"""Main entry point for backtest engine service"""

import asyncio
import logging
import os
import signal
import sys
from datetime import datetime, timedelta
from typing import Optional

import structlog
from prometheus_client import start_http_server

from .config import settings
from .engine import BacktestEngine, BacktestConfig
from .strategies import (
    EventDrivenMomentumStrategy,
    MigrationArbitrageStrategy,
    TailHedgingStrategy,
    CombinedStrategy,
)
from .ray_runner import DistributedBacktestEngine
from .grpc_server import DEFAULT_GRPC_PORT, create_grpc_server


# Configure structured logging
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.processors.JSONRenderer() if settings.log_format == "json" else structlog.dev.ConsoleRenderer(),
    ],
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger()


class BacktestService:
    """Backtest engine service"""
    
    def __init__(self):
        self.config = BacktestConfig(
            initial_cash=1_000_000,
            timescaledb_url=settings.timescaledb_url,
            market_data_grpc=f"{settings.market_data_grpc_host}:{settings.market_data_grpc_port}",
        )
        self.engine = BacktestEngine(self.config)
        self.distributed = DistributedBacktestEngine(
            ray_address=settings.ray_address,
            namespace=settings.ray_namespace,
        )
        self._shutdown = False
    
    async def run_scheduled_backtests(self):
        """Run scheduled backtests periodically"""
        logger.info("Starting scheduled backtest runner")
        
        strategies = [
            {
                "name": "EventDrivenMomentum",
                "class": "EventDrivenMomentumStrategy",
                "params": {"entry_threshold": 0.3, "exit_threshold": 0.1, "position_size": 0.1},
            },
            {
                "name": "MigrationArbitrage",
                "class": "MigrationArbitrageStrategy",
                "params": {"nist_milestone_weight": 0.1, "min_confidence": 0.7},
            },
            {
                "name": "TailHedging",
                "class": "TailHedgingStrategy",
                "params": {"hedge_ratio": 0.5, "rebalance_threshold": 0.01},
            },
            {
                "name": "Combined",
                "class": "CombinedStrategy",
                "params": {
                    "strategies": [
                        {
                            "class": "EventDrivenMomentumStrategy",
                            "params": {"entry_threshold": 0.3, "exit_threshold": 0.1, "position_size": 0.1},
                        },
                        {
                            "class": "MigrationArbitrageStrategy",
                            "params": {"nist_milestone_weight": 0.1, "min_confidence": 0.7},
                        },
                        {
                            "class": "TailHedgingStrategy",
                            "params": {"hedge_ratio": 0.5, "rebalance_threshold": 0.01},
                        },
                    ]
                },
            },
        ]
        
        while not self._shutdown:
            try:
                end = datetime.utcnow()
                start = end - timedelta(days=365)  # 1 year lookback
                
                logger.info("Running scheduled backtests", start=start.isoformat(), end=end.isoformat())
                
                results = self.distributed.run_strategy_comparison(
                    strategies=strategies,
                    start=start,
                    end=end,
                    config=self.config,
                    n_shards=4,
                )
                
                for name, result in results.items():
                    logger.info(
                        "Backtest completed",
                        strategy=name,
                        total_return=result.total_return,
                        sharpe=result.sharpe,
                        max_drawdown=result.max_drawdown,
                        num_trades=len(result.trades),
                    )
                
                # Save results to MinIO (placeholder)
                await self._save_results(results, end)
                
            except Exception as e:
                logger.error("Scheduled backtest failed", error=str(e))
            
            # Wait for next run (daily)
            await asyncio.sleep(86400)  # 24 hours
    
    async def _save_results(self, results: dict, run_time: datetime):
        """Save backtest results to MinIO"""
        # Placeholder - would save to MinIO bucket
        logger.info("Saving backtest results", run_time=run_time.isoformat())
    
    def shutdown(self):
        """Shutdown the service"""
        logger.info("Shutting down backtest service")
        self._shutdown = True
        self.distributed.shutdown()


async def main():
    # Start Prometheus metrics server
    start_http_server(settings.metrics_port)
    logger.info("Metrics server started", port=settings.metrics_port)

    grpc_server, bound_port = await create_grpc_server(port=DEFAULT_GRPC_PORT)
    await grpc_server.start()
    logger.info("gRPC server started", port=bound_port)

    service = BacktestService()

    # Handle shutdown signals
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, service.shutdown)

    try:
        await service.run_scheduled_backtests()
    except asyncio.CancelledError:
        pass
    finally:
        await grpc_server.stop(grace=5)
    finally:
        service.shutdown()
        logger.info("Backtest service stopped")


if __name__ == "__main__":
    asyncio.run(main())