"""Metrics computation for backtest results"""

from dataclasses import dataclass
import pandas as pd
import numpy as np
from typing import List

from .data import Fill


@dataclass
class BacktestMetrics:
    """Computed backtest metrics"""
    sharpe: float
    sortino: float
    max_drawdown: float
    calmar: float
    volatility: float
    total_return: float
    annualized_return: float
    win_rate: float
    profit_factor: float
    avg_trade_return: float
    max_consecutive_wins: int
    max_consecutive_losses: int


def compute_metrics(equity_curve: pd.Series, trades: List[Fill]) -> BacktestMetrics:
    """
    Compute standard backtest metrics from equity curve and trades.
    
    Args:
        equity_curve: Series of portfolio values indexed by timestamp
        trades: List of executed fills
        
    Returns:
        BacktestMetrics with all computed metrics
    """
    if len(equity_curve) < 2:
        return BacktestMetrics(
            sharpe=0.0, sortino=0.0, max_drawdown=0.0, calmar=0.0,
            volatility=0.0, total_return=0.0, annualized_return=0.0,
            win_rate=0.0, profit_factor=0.0, avg_trade_return=0.0,
            max_consecutive_wins=0, max_consecutive_losses=0
        )
    
    # Returns
    returns = equity_curve.pct_change().dropna()
    
    if len(returns) == 0:
        return BacktestMetrics(
            sharpe=0.0, sortino=0.0, max_drawdown=0.0, calmar=0.0,
            volatility=0.0, total_return=0.0, annualized_return=0.0,
            win_rate=0.0, profit_factor=0.0, avg_trade_return=0.0,
            max_consecutive_wins=0, max_consecutive_losses=0
        )
    
    # Annualization factor (daily data)
    ann_factor = np.sqrt(252)
    
    # Basic metrics
    mean_return = returns.mean()
    std_return = returns.std()
    volatility = std_return * ann_factor
    
    # Sharpe ratio
    sharpe = (mean_return / std_return * ann_factor) if std_return > 0 else 0.0
    
    # Sortino ratio (downside deviation)
    downside_returns = returns[returns < 0]
    downside_std = downside_returns.std() if len(downside_returns) > 0 else std_return
    sortino = (mean_return / downside_std * ann_factor) if downside_std > 0 else 0.0
    
    # Max drawdown
    cummax = equity_curve.cummax()
    drawdown = (equity_curve / cummax - 1).min()
    max_drawdown = drawdown
    
    # Total return
    total_return = (equity_curve.iloc[-1] / equity_curve.iloc[0]) - 1
    
    # Annualized return
    days = (equity_curve.index[-1] - equity_curve.index[0]).days
    if days > 0:
        annualized_return = (1 + total_return) ** (365 / days) - 1
    else:
        annualized_return = total_return
    
    # Calmar ratio
    calmar = annualized_return / abs(max_drawdown) if max_drawdown < 0 else 0.0
    
    # Trade-based metrics
    if trades:
        trade_returns = []
        for trade in trades:
            # Simplified: assume trade P&L based on fill vs next price
            # In practice, would track entry/exit pairs
            trade_returns.append(0.0)  # Placeholder
        
        if trade_returns:
            wins = [r for r in trade_returns if r > 0]
            losses = [r for r in trade_returns if r < 0]
            win_rate = len(wins) / len(trade_returns) if trade_returns else 0.0
            profit_factor = sum(wins) / abs(sum(losses)) if losses else float('inf')
            avg_trade_return = np.mean(trade_returns)
        else:
            win_rate = 0.0
            profit_factor = 0.0
            avg_trade_return = 0.0
        
        # Consecutive wins/losses
        max_consecutive_wins = 0
        max_consecutive_losses = 0
        current_wins = 0
        current_losses = 0
        
        for r in trade_returns:
            if r > 0:
                current_wins += 1
                current_losses = 0
                max_consecutive_wins = max(max_consecutive_wins, current_wins)
            elif r < 0:
                current_losses += 1
                current_wins = 0
                max_consecutive_losses = max(max_consecutive_losses, current_losses)
            else:
                current_wins = 0
                current_losses = 0
    else:
        win_rate = 0.0
        profit_factor = 0.0
        avg_trade_return = 0.0
        max_consecutive_wins = 0
        max_consecutive_losses = 0
    
    return BacktestMetrics(
        sharpe=sharpe,
        sortino=sortino,
        max_drawdown=max_drawdown,
        calmar=calmar,
        volatility=volatility,
        total_return=total_return,
        annualized_return=annualized_return,
        win_rate=win_rate,
        profit_factor=profit_factor,
        avg_trade_return=avg_trade_return,
        max_consecutive_wins=max_consecutive_wins,
        max_consecutive_losses=max_consecutive_losses
    )


def compute_rolling_metrics(
    equity_curve: pd.Series,
    window: int = 63  # ~3 months
) -> pd.DataFrame:
    """Compute rolling metrics over a window"""
    returns = equity_curve.pct_change().dropna()
    
    rolling = pd.DataFrame(index=returns.index)
    rolling['sharpe'] = returns.rolling(window).mean() / returns.rolling(window).std() * np.sqrt(252)
    rolling['volatility'] = returns.rolling(window).std() * np.sqrt(252)
    rolling['max_drawdown'] = (equity_curve / equity_curve.cummax() - 1).rolling(window).min()
    
    return rolling.dropna()