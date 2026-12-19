"""Metrics computation for backtest results"""

from dataclasses import dataclass
import pandas as pd
import numpy as np
from typing import List, Optional

from .data import Fill, OrderSide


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
    profit_factor: Optional[float]
    avg_trade_return: float
    max_consecutive_wins: int
    max_consecutive_losses: int


def _extract_round_trip_returns(trades: List[Fill]) -> List[float]:
    """Compute percentage returns for closed round-trip trades per symbol."""
    positions: dict[str, tuple[float, float]] = {}  # symbol -> (signed_size, avg_price)
    returns: List[float] = []

    for fill in trades:
        sym = fill.order.symbol
        size = fill.fill_size if fill.order.side == OrderSide.BUY else -fill.fill_size
        cur_size, cur_avg = positions.get(sym, (0.0, 0.0))

        if cur_size == 0.0 or (cur_size > 0 and size > 0) or (cur_size < 0 and size < 0):
            new_size = cur_size + size
            if new_size != 0.0:
                new_avg = (abs(cur_size) * cur_avg + abs(size) * fill.fill_price) / abs(new_size)
            else:
                new_avg = 0.0
            positions[sym] = (new_size, new_avg)
        else:
            closed_qty = min(abs(cur_size), abs(size))
            if cur_size > 0:
                pnl = (fill.fill_price - cur_avg) * closed_qty - fill.commission
            else:
                pnl = (cur_avg - fill.fill_price) * closed_qty - fill.commission
            notional = cur_avg * closed_qty
            if notional > 0:
                returns.append(pnl / notional)

            new_size = cur_size + size
            if new_size == 0.0:
                positions[sym] = (0.0, 0.0)
            elif (cur_size > 0 and new_size < 0) or (cur_size < 0 and new_size > 0):
                positions[sym] = (new_size, fill.fill_price)
            else:
                positions[sym] = (new_size, cur_avg)

    return returns


def compute_metrics(
    equity_curve: pd.Series,
    trades: List[Fill],
    risk_free_rate: float = 0.0,
) -> BacktestMetrics:
    """
    Compute standard backtest metrics from equity curve and trades.
    
    Args:
        equity_curve: Series of portfolio values indexed by timestamp
        trades: List of executed fills
        
    Returns:
        BacktestMetrics with all computed metrics
    """
    # Resample to daily bars if DatetimeIndex
    if isinstance(equity_curve.index, pd.DatetimeIndex):
        equity_curve = equity_curve.resample("1D").last().dropna()

    if len(equity_curve) < 2:
        return BacktestMetrics(
            sharpe=0.0, sortino=0.0, max_drawdown=0.0, calmar=0.0,
            volatility=0.0, total_return=0.0, annualized_return=0.0,
            win_rate=0.0, profit_factor=None, avg_trade_return=0.0,
            max_consecutive_wins=0, max_consecutive_losses=0
        )

    # Returns
    returns = equity_curve.pct_change().dropna()
    
    if len(returns) == 0:
        return BacktestMetrics(
            sharpe=0.0, sortino=0.0, max_drawdown=0.0, calmar=0.0,
            volatility=0.0, total_return=0.0, annualized_return=0.0,
            win_rate=0.0, profit_factor=None, avg_trade_return=0.0,
            max_consecutive_wins=0, max_consecutive_losses=0
        )
    
    # Annualization factor (daily data)
    ann_factor = np.sqrt(252)
    excess_returns = returns - (risk_free_rate / 252.0)
    
    # Basic metrics
    mean_excess = excess_returns.mean()
    std_return = excess_returns.std()
    volatility = returns.std() * ann_factor
    
    # Sharpe ratio
    sharpe = (mean_excess / std_return * ann_factor) if std_return > 0 else 0.0
    
    # Sortino ratio (downside deviation)
    downside_dev = float(np.sqrt(np.mean(np.minimum(excess_returns.values, 0.0) ** 2)))
    sortino = (mean_excess / downside_dev * ann_factor) if downside_dev > 0 else 0.0
    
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
    
    # Trade-based metrics from round trips
    if trades:
        trade_returns = _extract_round_trip_returns(trades)

        if trade_returns:
            wins = [r for r in trade_returns if r > 0]
            losses = [r for r in trade_returns if r < 0]
            win_rate = len(wins) / len(trade_returns)
            profit_factor = (sum(wins) / abs(sum(losses))) if losses else None
            avg_trade_return = float(np.mean(trade_returns))
        else:
            win_rate = 0.0
            profit_factor = None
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