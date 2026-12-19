"""Trading strategies for backtest engine"""

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Optional, List
from dataclasses import dataclass

from .data import Signal, MarketData, Order, OrderSide, OrderType, ClaimType


class Strategy(ABC):
    """Base strategy class"""
    
    def __init__(self, name: str = ""):
        self.name = name or self.__class__.__name__
        self.position = 0.0

    @abstractmethod
    def on_signal(self, signal: Signal, data: MarketData) -> Optional[Order]:
        """Called on each signal with point-in-time market data"""
        pass

    def reset(self):
        """Reset strategy state"""
        self.position = 0.0


class EventDrivenMomentumStrategy(Strategy):
    """
    Long vol / short BTC on high-credibility bound improvements.
    Enters short BTC position when break_prob_1y exceeds entry_threshold.
    Exits when break_prob_1y falls below exit_threshold.
    """
    
    def __init__(
        self,
        entry_threshold: float = 0.3,
        exit_threshold: float = 0.1,
        position_size: float = 0.1,
        max_position: float = 0.2,
    ):
        super().__init__("EventDrivenMomentum")
        self.entry_threshold = entry_threshold
        self.exit_threshold = exit_threshold
        self.position_size = position_size
        self.max_position = max_position
        self.position = 0.0

    def on_signal(self, signal: Signal, data: MarketData) -> Optional[Order]:
        # Only trade BTC-USD
        if data.symbol != "BTC-USD":
            return None

        # Entry: break_prob_1y exceeds threshold and we're not already short
        if signal.break_prob_1y > self.entry_threshold and self.position >= -self.max_position:
            size = min(self.position_size, self.max_position - abs(self.position))
            if size > 0:
                self.position -= size
                return Order(
                    side=OrderSide.SELL,
                    symbol="BTC-USD",
                    size=size,
                    order_type=OrderType.MARKET,
                    timestamp=signal.timestamp
                )

        # Exit: break_prob_1y falls below exit threshold and we're short
        elif signal.break_prob_1y < self.exit_threshold and self.position < 0:
            size = abs(self.position)
            self.position = 0
            return Order(
                side=OrderSide.BUY,
                symbol="BTC-USD",
                size=size,
                order_type=OrderType.MARKET,
                timestamp=signal.timestamp
            )

        return None


class MigrationArbitrageStrategy(Strategy):
    """
    Long PQC tokens / short ECC assets on NIST milestones.
    Triggers on NIST milestone signals with high confidence.
    """
    
    def __init__(
        self,
        nist_milestone_weight: float = 0.1,
        max_position: float = 0.2,
        min_confidence: float = 0.7,
    ):
        super().__init__("MigrationArbitrage")
        self.nist_milestone_weight = nist_milestone_weight
        self.max_position = max_position
        self.min_confidence = min_confidence
        self.position = 0.0

    def on_signal(self, signal: Signal, data: MarketData) -> Optional[Order]:
        # Only act on NIST milestone claims with high confidence
        if signal.claim_type != ClaimType.NIST_MILESTONE:
            return None
        
        if signal.confidence < self.min_confidence:
            return None

        # Long PQC token (QRL-USD)
        if data.symbol == "QRL-USD" and self.position < self.max_position:
            size = min(self.nist_milestone_weight, self.max_position - self.position)
            if size > 0:
                self.position += size
                return Order(
                    side=OrderSide.BUY,
                    symbol="QRL-USD",
                    size=size,
                    order_type=OrderType.MARKET,
                    timestamp=signal.timestamp
                )

        # Short ECC asset (BTC-USD)
        elif data.symbol == "BTC-USD" and self.position > -self.max_position:
            size = min(self.nist_milestone_weight, self.max_position + self.position)
            if size > 0:
                self.position -= size
                return Order(
                    side=OrderSide.SELL,
                    symbol="BTC-USD",
                    size=size,
                    order_type=OrderType.MARKET,
                    timestamp=signal.timestamp
                )

        return None


class TailHedgingStrategy(Strategy):
    """
    Permanent put spread funded by call premium.
    Dynamic hedge sizing based on break probability.
    """
    
    def __init__(
        self,
        hedge_ratio: float = 0.5,
        rebalance_threshold: float = 0.01,
        max_hedge: float = 1.0,
    ):
        super().__init__("TailHedging")
        self.hedge_ratio = hedge_ratio
        self.rebalance_threshold = rebalance_threshold
        self.max_hedge = max_hedge
        self.position = 0.0  # Current hedge ratio

    def on_signal(self, signal: Signal, data: MarketData) -> Optional[Order]:
        # Only hedge BTC options
        if data.symbol not in ["BTC-USD-put", "BTC-USD-call"]:
            return None

        # Target hedge based on break probability
        target_hedge = self.hedge_ratio * signal.break_prob_1y
        target_hedge = min(target_hedge, self.max_hedge)

        delta = target_hedge - self.position

        if abs(delta) > self.rebalance_threshold:
            if delta > 0:
                # Need more hedge - buy puts
                self.position += delta
                return Order(
                    side=OrderSide.BUY,
                    symbol="BTC-USD-put",
                    size=delta,
                    order_type=OrderType.MARKET,
                    timestamp=signal.timestamp
                )
            else:
                # Reduce hedge - sell puts
                self.position += delta  # delta is negative
                return Order(
                    side=OrderSide.SELL,
                    symbol="BTC-USD-put",
                    size=abs(delta),
                    order_type=OrderType.MARKET,
                    timestamp=signal.timestamp
                )

        return None


class CombinedStrategy(Strategy):
    """
    Combines multiple strategies with weights.
    """
    
    def __init__(self, strategies: List[Any], weights: Optional[List[float]] = None):
        super().__init__("CombinedStrategy")
        strategy_map = {
            "EventDrivenMomentumStrategy": EventDrivenMomentumStrategy,
            "MigrationArbitrageStrategy": MigrationArbitrageStrategy,
            "TailHedgingStrategy": TailHedgingStrategy,
        }
        resolved: List[Strategy] = []
        for s in strategies:
            if isinstance(s, dict):
                cls_name = s["class"]
                cls = strategy_map.get(cls_name)
                if cls is None:
                    raise ValueError(f"Unknown strategy class: {cls_name}")
                resolved.append(cls(**s.get("params", {})))
            else:
                resolved.append(s)
        self.strategies = resolved
        self.weights = weights or ([1.0 / len(resolved)] * len(resolved) if resolved else [])

    def on_signal(self, signal: Signal, data: MarketData) -> Optional[Order]:
        orders = []
        for strategy, weight in zip(self.strategies, self.weights):
            order = strategy.on_signal(signal, data)
            if order:
                order.size *= weight
                orders.append(order)
        
        if not orders:
            return None
        
        # Combine orders for same symbol/side
        combined = {}
        for order in orders:
            key = (order.symbol, order.side)
            if key not in combined:
                combined[key] = Order(
                    side=order.side,
                    symbol=order.symbol,
                    size=0,
                    order_type=order.order_type,
                    timestamp=order.timestamp
                )
            combined[key].size += order.size
        
        # Return first combined order (in practice, would return all)
        return next(iter(combined.values()))