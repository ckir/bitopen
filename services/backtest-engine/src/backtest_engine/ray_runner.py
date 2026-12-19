"""Distributed backtesting with Ray"""

import ray
from datetime import datetime
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from .engine import BacktestEngine, BacktestConfig
from .strategies import Strategy
from .data import BacktestResult


@dataclass
class BacktestShardConfig:
    """Configuration for a single backtest shard"""
    strategy_class: str
    strategy_params: Dict[str, Any]
    start: datetime
    end: datetime
    config: BacktestConfig
    end_inclusive: bool = True


@ray.remote
def run_backtest_shard(shard_config: BacktestShardConfig) -> BacktestResult:
    """
    Run a single backtest shard on a Ray worker.
    
    This function must be picklable, so we pass strategy class name and params
    instead of the strategy instance.
    """
    # Import inside function for Ray serialization
    from backtest_engine.strategies import (
        EventDrivenMomentumStrategy,
        MigrationArbitrageStrategy,
        TailHedgingStrategy,
        CombinedStrategy
    )
    
    strategy_map = {
        "EventDrivenMomentumStrategy": EventDrivenMomentumStrategy,
        "MigrationArbitrageStrategy": MigrationArbitrageStrategy,
        "TailHedgingStrategy": TailHedgingStrategy,
        "CombinedStrategy": CombinedStrategy,
    }
    
    strategy_class = strategy_map.get(shard_config.strategy_class)
    if not strategy_class:
        raise ValueError(f"Unknown strategy class: {shard_config.strategy_class}")
    
    strategy = strategy_class(**shard_config.strategy_params)
    engine = BacktestEngine(shard_config.config)
    
    return engine.run(
        strategy,
        shard_config.start,
        shard_config.end,
        end_inclusive=shard_config.end_inclusive,
    )


def run_distributed_backtest(
    strategy_configs: List[Dict[str, Any]],
    start: datetime,
    end: datetime,
    config: Optional[BacktestConfig] = None,
    n_shards: int = 10,
    ray_address: Optional[str] = None,
    manage_ray: Optional[bool] = None,
) -> List[BacktestResult]:
    """
    Run multiple backtests in parallel using Ray.
    
    Args:
        strategy_configs: List of strategy configurations (class + params)
        start: Start date for all backtests
        end: End date for all backtests
        config: BacktestConfig to use
        n_shards: Number of time shards per strategy (for walk-forward)
        ray_address: Ray cluster address (None for local)
        
    Returns:
        List of BacktestResult for each strategy
    """
    if manage_ray is None:
        manage_ray = not ray.is_initialized()
    if manage_ray:
        if ray_address:
            ray.init(address=ray_address, ignore_reinit_error=True)
        else:
            ray.init(ignore_reinit_error=True)
    
    try:
        config = config or BacktestConfig()
        
        # Create shards for each strategy
        shard_configs = []
        
        if n_shards > 1:
            # Walk-forward: split date range into shards
            shard_duration = (end - start) / n_shards
            for i, strat_cfg in enumerate(strategy_configs):
                for shard_idx in range(n_shards):
                    shard_start = start + shard_duration * shard_idx
                    shard_end = start + shard_duration * (shard_idx + 1)
                    
                    shard_configs.append(BacktestShardConfig(
                        strategy_class=strat_cfg["class"],
                        strategy_params=strat_cfg.get("params", {}),
                        start=shard_start,
                        end=shard_end,
                        config=config,
                        end_inclusive=(shard_idx == n_shards - 1),
                    ))
        else:
            # Single shard per strategy
            for strat_cfg in strategy_configs:
                shard_configs.append(BacktestShardConfig(
                    strategy_class=strat_cfg["class"],
                    strategy_params=strat_cfg.get("params", {}),
                    start=start,
                    end=end,
                    config=config
                ))
        
        # Submit all shards to Ray
        futures = [run_backtest_shard.remote(cfg) for cfg in shard_configs]
        
        # Collect results
        results = ray.get(futures)
        
        return results
        
    finally:
        if manage_ray:
            ray.shutdown()


class DistributedBacktestEngine:
    """Manages distributed backtesting with Ray"""
    
    def __init__(self, ray_address: Optional[str] = None, namespace: str = "backtest"):
        self.ray_address = ray_address
        self.namespace = namespace
        self._initialized = False
    
    def initialize(self):
        """Initialize Ray connection"""
        if not self._initialized:
            if self.ray_address:
                ray.init(address=self.ray_address, namespace=self.namespace, ignore_reinit_error=True)
            else:
                ray.init(namespace=self.namespace, ignore_reinit_error=True)
            self._initialized = True
    
    def run_strategy_comparison(
        self,
        strategies: List[Dict[str, Any]],
        start: datetime,
        end: datetime,
        config: Optional[BacktestConfig] = None,
        n_shards: int = 1
    ) -> Dict[str, BacktestResult]:
        """Run multiple strategies and return results by strategy name"""
        self.initialize()
        
        config = config or BacktestConfig()
        results = run_distributed_backtest(
            strategy_configs=strategies,
            start=start,
            end=end,
            config=config,
            n_shards=n_shards,
            ray_address=self.ray_address,
            manage_ray=False,
        )
        
        # Map results back to strategy names
        result_map = {}
        for i, strat_cfg in enumerate(strategies):
            name = strat_cfg.get("name", strat_cfg["class"])
            if n_shards > 1:
                # Aggregate shard results
                strategy_results = results[i * n_shards:(i + 1) * n_shards]
                result_map[name] = self._aggregate_results(strategy_results)
            else:
                result_map[name] = results[i]
        
        return result_map
    
    def _aggregate_results(self, shard_results: List[BacktestResult]) -> BacktestResult:
        """Aggregate multiple shard results into single result"""
        if not shard_results:
            return None
        
        if len(shard_results) == 1:
            return shard_results[0]
        
        # Compound equity curves across shards
        all_equity = []
        all_trades = []
        base_cash = shard_results[0].initial_cash
        scale = 1.0
        for r in shard_results:
            factor = scale * (base_cash / r.initial_cash) if r.initial_cash else scale
            for ts, val in r.equity_curve:
                all_equity.append((ts, val * factor))
            all_trades.extend(r.trades)
            scale *= (1.0 + r.total_return)
        
        # Sort by timestamp
        all_equity.sort(key=lambda x: x[0])
        
        # Compute aggregated metrics
        from .metrics import compute_metrics
        import pandas as pd
        
        dates, values = zip(*all_equity)
        equity_series = pd.Series(values, index=pd.DatetimeIndex(dates))
        metrics = compute_metrics(equity_series, all_trades)
        
        final_value = base_cash * scale
        total_return = scale - 1.0
        days = (dates[-1] - dates[0]).days
        annualized_return = (1 + total_return) ** (365 / days) - 1 if days > 0 else total_return
        
        return BacktestResult(
            strategy_name=shard_results[0].strategy_name,
            start_date=shard_results[0].start_date,
            end_date=shard_results[-1].end_date,
            initial_cash=base_cash,
            final_value=final_value,
            total_return=total_return,
            annualized_return=annualized_return,
            sharpe=metrics.sharpe,
            sortino=metrics.sortino,
            max_drawdown=metrics.max_drawdown,
            calmar=metrics.calmar,
            volatility=metrics.volatility,
            trades=all_trades,
            equity_curve=all_equity,
            metrics=metrics.__dict__
        )
    
    def shutdown(self):
        """Shutdown Ray connection"""
        if self._initialized:
            ray.shutdown()
            self._initialized = False