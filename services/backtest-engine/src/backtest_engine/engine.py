"""Core backtest engine with point-in-time enforcement"""

from datetime import datetime, timedelta
from typing import Optional, List
import pandas as pd
import numpy as np

from .config import BacktestConfig, settings
from .data import (
    Signal, MarketData, Order, Fill, Portfolio, BacktestResult,
    LookaheadBiasError, OrderSide
)
from .strategies import Strategy
from .data_provider import BacktestDataProvider
from .metrics import compute_metrics


class ExecutionEngine:
    """Simulates order execution with slippage and commission"""
    
    def __init__(self, config: BacktestConfig):
        self.config = config

    def execute(self, order: Order, market_data: MarketData) -> Fill:
        """Execute an order against market data"""
        # Apply slippage
        slippage = self.config.slippage_bps / 10000  # bps to decimal
        if order.side == OrderSide.BUY:
            fill_price = market_data.close * (1 + slippage)
        else:
            fill_price = market_data.close * (1 - slippage)
        
        # Use order price for limit orders
        if order.order_type.value == "limit" and order.price is not None:
            if order.side == OrderSide.BUY and fill_price > order.price:
                fill_price = order.price
            elif order.side == OrderSide.SELL and fill_price < order.price:
                fill_price = order.price
        
        commission = fill_price * order.size * (self.config.commission_bps / 10000)
        
        return Fill(
            order=order,
            fill_price=fill_price,
            fill_size=order.size,
            fill_time=order.timestamp or market_data.timestamp,
            commission=commission,
            slippage=slippage
        )


class BacktestEngine:
    """
    Point-in-time backtest engine.
    
    Key invariant: Strategy only sees market data with timestamp <= signal.timestamp
    """
    
    def __init__(self, config: Optional[BacktestConfig] = None):
        self.config = config or BacktestConfig()
        self.data_provider = BacktestDataProvider(self.config)
        self.execution = ExecutionEngine(self.config)
        self._current_signal: Optional[Signal] = None

    def run(
        self,
        strategy: Strategy,
        start: datetime,
        end: datetime,
        initial_cash: Optional[float] = None,
        end_inclusive: bool = True,
    ) -> BacktestResult:
        """
        Run backtest for a strategy over a date range.
        
        Args:
            strategy: Strategy to test
            start: Start date (inclusive)
            end: End date (inclusive)
            initial_cash: Override initial cash
            
        Returns:
            BacktestResult with metrics and equity curve
        """
        # Initialize portfolio
        cash = initial_cash or self.config.initial_cash
        portfolio = Portfolio(
            initial_cash=cash,
            cash=cash
        )
        
        # Record initial equity
        portfolio.equity_curve.append((start, portfolio.total_value()))
        
        # Reset strategy
        strategy.reset()
        
        # Get all signals in range
        signals = self.data_provider.signals.get_range(start, end, end_inclusive=end_inclusive)
        
        if not signals:
            return self._compute_results(strategy.name, start, end, portfolio)
        
        # Process each signal chronologically
        for signal in signals:
            self._current_signal = signal
            
            # Get point-in-time market data snapshot
            market_snapshot = self.data_provider.market_data.get_as_of(
                signal.timestamp,
                lookback_days=self.config.lookback_days
            )
            
            if market_snapshot.empty:
                continue

            if market_snapshot.index.max() > signal.timestamp:
                raise LookaheadBiasError(
                    f"Market snapshot timestamp {market_snapshot.index.max()} > signal timestamp {signal.timestamp}"
                )
            
            # Get latest market data for signal's primary symbol
            # Default to BTC-USD for crypto signals
            primary_symbol = "BTC-USD"
            latest_market = self._get_latest_market(market_snapshot, primary_symbol)
            
            if latest_market is None:
                continue
            
            # Create MarketData object for strategy
            # Strategy only sees data up to signal.timestamp
            market_data = MarketData(
                timestamp=signal.timestamp,
                symbol=primary_symbol,
                open=latest_market.open,
                high=latest_market.high,
                low=latest_market.low,
                close=latest_market.close,
                volume=latest_market.volume
            )
            
            # Check for lookahead bias - ensure market_data.timestamp <= signal.timestamp
            if market_data.timestamp > signal.timestamp:
                raise LookaheadBiasError(
                    f"Market data timestamp {market_data.timestamp} > signal timestamp {signal.timestamp}"
                )
            
            # Mark-to-market positions with current prices
            prices = {primary_symbol: latest_market.close}
            portfolio.mark_to_market(prices)
            
            # Get order from strategy
            order = strategy.on_signal(signal, market_data)
            
            if order:
                # Validate order doesn't use future data
                self._validate_order(order, signal)
                
                # Execute order
                fill = self.execution.execute(order, market_data)
                portfolio.update(fill)
                
                # Re-mark-to-market after fill
                portfolio.mark_to_market(prices)
            
            # Record equity on every signal (not just when trades happen)
            portfolio.equity_curve.append((signal.timestamp, portfolio.total_value(prices)))
        
        # Compute final metrics
        return self._compute_results(strategy.name, start, end, portfolio)

    def _get_latest_market(self, snapshot: pd.DataFrame, symbol: str) -> Optional[MarketData]:
        """Get latest market data for symbol from snapshot"""
        if 'symbol' in snapshot.columns:
            symbol_data = snapshot[snapshot['symbol'] == symbol]
        else:
            symbol_data = snapshot
        
        if symbol_data.empty:
            return None
        
        latest = symbol_data.iloc[-1]
        return MarketData(
            timestamp=latest.name.to_pydatetime() if hasattr(latest.name, 'to_pydatetime') else latest.name,
            symbol=symbol,
            open=latest.get('open', latest['close']),
            high=latest.get('high', latest['close']),
            low=latest.get('low', latest['close']),
            close=latest['close'],
            volume=latest.get('volume', 0)
        )

    def _validate_order(self, order: Order, signal: Signal):
        """Validate order doesn't contain lookahead bias"""
        if order.timestamp and order.timestamp > signal.timestamp:
            raise LookaheadBiasError(
                f"Order timestamp {order.timestamp} > signal timestamp {signal.timestamp}"
            )

    def _compute_results(
        self,
        strategy_name: str,
        start: datetime,
        end: datetime,
        portfolio: Portfolio
    ) -> BacktestResult:
        """Compute backtest results and metrics"""
        equity_curve = portfolio.equity_curve
        
        if not equity_curve:
            # No trades executed
            return BacktestResult(
                strategy_name=strategy_name,
                start_date=start,
                end_date=end,
                initial_cash=portfolio.initial_cash,
                final_value=portfolio.initial_cash,
                total_return=0.0,
                annualized_return=0.0,
                sharpe=0.0,
                sortino=0.0,
                max_drawdown=0.0,
                calmar=0.0,
                volatility=0.0,
                trades=portfolio.trades,
                equity_curve=equity_curve
            )
        
        # Convert to series for metrics
        dates, values = zip(*equity_curve)
        equity_series = pd.Series(values, index=pd.DatetimeIndex(dates))
        
        metrics = compute_metrics(equity_series, portfolio.trades)
        
        total_return = (equity_series.iloc[-1] / equity_series.iloc[0]) - 1
        days = (end - start).days or 1
        annualized_return = (1 + total_return) ** (365 / days) - 1
        
        return BacktestResult(
            strategy_name=strategy_name,
            start_date=start,
            end_date=end,
            initial_cash=portfolio.initial_cash,
            final_value=equity_series.iloc[-1],
            total_return=total_return,
            annualized_return=annualized_return,
            sharpe=metrics.sharpe,
            sortino=metrics.sortino,
            max_drawdown=metrics.max_drawdown,
            calmar=metrics.calmar,
            volatility=metrics.volatility,
            trades=portfolio.trades,
            equity_curve=equity_curve,
            metrics=metrics.__dict__
        )