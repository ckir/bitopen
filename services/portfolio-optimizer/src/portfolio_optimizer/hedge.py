"""Hedge optimization and instrument selection."""

from dataclasses import dataclass
from typing import Literal
import numpy as np
import structlog

logger = structlog.get_logger()


InstrumentType = Literal["put_spread", "variance_swap", "digital_option"]


@dataclass
class HedgeRecommendation:
    """Recommendation for cryptographic risk hedge."""
    instrument: InstrumentType
    notional: float
    cost_bps: float
    expiry: float  # years
    strikes: list[float]
    details: dict = None
    
    def __post_init__(self):
        if self.details is None:
            self.details = {}


@dataclass
class InstrumentPrice:
    """Price and details for a hedge instrument."""
    instrument: InstrumentType
    notional: float
    cost_bps: float
    expiry: float
    strikes: list[float]
    details: dict = None
    
    def __post_init__(self):
        if self.details is None:
            self.details = {}


class HedgeOptimizer:
    """
    Optimize hedge instrument selection for cryptographic risk.
    
    Computes required hedge notional and selects cheapest instrument
    meeting cost constraints.
    """
    
    def __init__(
        self,
        risk_free_rate: float = 0.04,
        implied_vol: float = 0.6,
        skew: float = 0.05,
    ):
        self.r = risk_free_rate
        self.iv = implied_vol
        self.skew = skew
    
    def compute_hedge(
        self,
        portfolio_value: float,
        portfolio_beta: float,
        break_prob_1y: float,
        max_hedge_cost_bps: float,
        hedge_horizon_years: float = 1.0,
    ) -> HedgeRecommendation:
        """
        Compute optimal hedge for cryptographic risk.
        
        Required hedge notional = portfolio_value * portfolio_beta * break_prob_1y
        
        This represents the expected loss from a cryptographic break event,
        scaled by the portfolio's sensitivity to break probability changes.
        
        Args:
            portfolio_value: Total portfolio value in USD
            portfolio_beta: Portfolio cryptographic beta
            break_prob_1y: 1-year probability of ECDLP break
            max_hedge_cost_bps: Maximum hedge cost in basis points per year
            hedge_horizon_years: Hedge horizon in years
            
        Returns:
            HedgeRecommendation with optimal instrument
        """
        # Target notional: expected loss from break event
        target_notional = portfolio_value * portfolio_beta * break_prob_1y
        
        logger.info(
            "Computing hedge",
            portfolio_value=portfolio_value,
            portfolio_beta=portfolio_beta,
            break_prob_1y=break_prob_1y,
            target_notional=target_notional,
            max_cost_bps=max_hedge_cost_bps,
        )
        
        # Price each instrument
        instruments = {
            "put_spread": self._price_put_spread(target_notional, hedge_horizon_years),
            "variance_swap": self._price_variance_swap(target_notional, hedge_horizon_years),
            "digital_option": self._price_digital_option(target_notional, hedge_horizon_years),
        }
        
        # Filter viable instruments (within cost budget)
        viable = {
            k: v for k, v in instruments.items() 
            if v.cost_bps <= max_hedge_cost_bps
        }
        
        if not viable:
            # No instrument meets cost constraint - return cheapest anyway with warning
            logger.warning(
                "No instrument within cost budget, returning cheapest",
                max_cost_bps=max_hedge_cost_bps,
                cheapest_cost_bps=min(v.cost_bps for v in instruments.values()),
            )
            best = min(instruments.values(), key=lambda x: x.cost_bps)
        else:
            # Select cheapest viable instrument
            best = min(viable.values(), key=lambda x: x.cost_bps)
        
        return HedgeRecommendation(
            instrument=best.instrument,
            notional=best.notional,
            cost_bps=best.cost_bps,
            expiry=best.expiry,
            strikes=best.strikes,
            details=best.details,
        )
    
    def _price_put_spread(self, notional: float, expiry: float) -> InstrumentPrice:
        """
        Price a put spread: long put at K1, short put at K2 < K1.
        
        This provides downside protection between K2 and K1.
        Cost ≈ notional * (P(K1) - P(K2)) / S0
        """
        # Strikes as % of spot: K1 = 95%, K2 = 85% (10% wide spread)
        k1 = 0.95
        k2 = 0.85
        
        # Black-Scholes put prices (simplified)
        # Using implied vol with skew adjustment
        vol_k1 = self.iv * (1 - self.skew * (1 - k1))
        vol_k2 = self.iv * (1 - self.skew * (1 - k2))
        
        p1 = self._bs_put(1.0, k1, expiry, self.r, vol_k1)
        p2 = self._bs_put(1.0, k2, expiry, self.r, vol_k2)
        
        # Spread cost as fraction of notional
        spread_cost = p1 - p2
        cost_bps = spread_cost * 10000  # Convert to bps
        
        return InstrumentPrice(
            instrument="put_spread",
            notional=notional,
            cost_bps=cost_bps,
            expiry=expiry,
            strikes=[k1, k2],
            details={
                "long_strike": k1,
                "short_strike": k2,
                "long_put_price": p1,
                "short_put_price": p2,
                "spread_width": k1 - k2,
            }
        )
    
    def _price_variance_swap(self, notional: float, expiry: float) -> InstrumentPrice:
        """
        Price a variance swap on break probability process.
        
        Variance swap pays (realized_var - strike_var) * vega_notional
        """
        # Variance strike = (implied_vol)^2
        var_strike = self.iv ** 2
        
        # Approximate fair value of variance swap
        # For crypto assets, variance risk premium ~ 5-10% of implied variance
        vrp = 0.05  # variance risk premium
        fair_var_strike = var_strike * (1 + vrp)
        
        # Cost as fraction of vega notional
        # Vega notional = notional / (2 * sqrt(var_strike) * sqrt(expiry))
        vega_notional = notional / (2 * self.iv * np.sqrt(expiry))
        cost = vega_notional * (fair_var_strike - var_strike) * expiry
        cost_bps = (cost / notional) * 10000
        
        return InstrumentPrice(
            instrument="variance_swap",
            notional=notional,
            cost_bps=cost_bps,
            expiry=expiry,
            strikes=[fair_var_strike],
            details={
                "variance_strike": fair_var_strike,
                "implied_variance": var_strike,
                "variance_risk_premium": vrp,
                "vega_notional": vega_notional,
            }
        )
    
    def _price_digital_option(self, notional: float, expiry: float) -> InstrumentPrice:
        """
        Price a digital (binary) option on break probability.
        
        Pays notional if break_prob > strike at expiry.
        """
        # Digital option: pays 1 if break_prob > K
        # Price ≈ e^(-rT) * N(d2) where d2 = (ln(S/K) + (r - 0.5*σ^2)T) / (σ√T)
        # For break probability, we model as a bounded process
        
        # Use break probability level as "spot"
        # Current break_prob ~ 0.05-0.15, strike at 0.20 (significant break)
        spot = 0.10  # Current 1y break prob
        strike = 0.20  # Trigger level
        
        # Volatility of break probability process
        break_vol = 0.3  # Lower uncertainty
        
        d2 = (np.log(spot / strike) + (self.r - 0.5 * break_vol**2) * expiry) / (break_vol * np.sqrt(expiry))
        from scipy.stats import norm
        digital_price = np.exp(-self.r * expiry) * norm.cdf(d2)
        
        cost = digital_price * notional
        cost_bps = (cost / notional) * 10000
        
        return InstrumentPrice(
            instrument="digital_option",
            notional=notional,
            cost_bps=cost_bps,
            expiry=expiry,
            strikes=[strike],
            details={
                "strike_prob": strike,
                "spot_prob": spot,
                "digital_price": digital_price,
                "break_vol": break_vol,
            }
        )
    
    @staticmethod
    def _bs_put(S: float, K: float, T: float, r: float, sigma: float) -> float:
        """Black-Scholes put option price (per unit notional)."""
        from scipy.stats import norm
        
        d1 = (np.log(S / K) + (r + 0.5 * sigma**2) * T) / (sigma * np.sqrt(T))
        d2 = d1 - sigma * np.sqrt(T)
        
        put_price = K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)
        return put_price