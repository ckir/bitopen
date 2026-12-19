"""
Cryptanalytic Factor Library

Provides factors derived from cryptanalytic signal engine output.
These factors quantify ECDLP break risk for secp256k1 and P-256 curves.

Factors:
- break_prob_1y: 1-year probability of ECDLP break
- break_prob_5y: 5-year probability of ECDLP break
- expected_constant: Expected constant in L[1/2, c] complexity
- confidence: Signal confidence score (0-1)
- signal_count: Number of signals in time window
- constant_trajectory: Time series of expected_constant with confidence bands
- hidden_constant_estimate: Market-implied hidden constant estimate
"""

import logging
from datetime import datetime
from typing import Any, Literal

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


class CryptanalyticFactorLibrary:
    """
    Factor library for cryptanalytic signals and derived metrics.
    
    Connects to TimescaleDB to fetch signal data and compute factors.
    All factors return pandas Series/DataFrame with datetime index.
    """
    
    def __init__(self, db_or_engine: Engine | str):
        """
        Initialize factor library with database connection.
        
        Args:
            db_or_engine: PostgreSQL/TimescaleDB connection URL or SQLAlchemy Engine
        """
        if isinstance(db_or_engine, Engine):
            self.engine: Engine = db_or_engine
        else:
            self.engine: Engine = create_engine(db_or_engine, pool_pre_ping=True)
        self._factor_methods = {
            "break_prob_1y": self._break_prob_1y,
            "break_prob_5y": self._break_prob_5y,
            "expected_constant": self._expected_constant,
            "confidence": self._confidence,
            "signal_count": self._signal_count,
            "constant_trajectory": self._constant_trajectory,
            "hidden_constant_estimate": self._hidden_constant_estimate,
            "signal_quality": self._signal_quality,
        }
    
    def get_factor(
        self,
        name: str,
        curve: str,
        start: str | datetime,
        end: str | datetime | None = None,
        **kwargs: Any,
    ) -> pd.Series | pd.DataFrame:
        """
        Get a factor by name.
        
        Args:
            name: Factor name (see class docstring for available factors)
            curve: Curve name (e.g., "secp256k1", "P-256")
            start: Start date (ISO format string or datetime)
            end: End date (ISO format string or datetime), defaults to now
            **kwargs: Additional factor-specific parameters
            
        Returns:
            pandas Series or DataFrame with datetime index
            
        Raises:
            ValueError: If factor name is unknown
        """
        if name not in self._factor_methods:
            available = ", ".join(sorted(self._factor_methods.keys()))
            raise ValueError(f"Unknown factor: {name}. Available: {available}")
        
        # Normalize dates
        if isinstance(start, str):
            start = pd.Timestamp(start)
        if end is None:
            end = pd.Timestamp.now(tz="UTC")
        elif isinstance(end, str):
            end = pd.Timestamp(end)
        
        logger.info(f"Fetching factor '{name}' for {curve} from {start} to {end}")
        return self._factor_methods[name](curve, start, end, **kwargs)
    
    def list_factors(self) -> list[str]:
        """Return list of available factor names."""
        return sorted(self._factor_methods.keys())
    
    # --- Private factor implementations ---
    
    def _break_prob_1y(self, curve: str, start: pd.Timestamp, end: pd.Timestamp, **kwargs: Any) -> pd.Series:
        """1-year break probability time series."""
        sql = """
        SELECT timestamp, break_prob_1y
        FROM signals
        WHERE curve = :curve
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params={"curve": curve, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        return df["break_prob_1y"].rename("break_prob_1y")
    
    def _break_prob_5y(self, curve: str, start: pd.Timestamp, end: pd.Timestamp, **kwargs: Any) -> pd.Series:
        """5-year break probability time series."""
        sql = """
        SELECT timestamp, break_prob_5y
        FROM signals
        WHERE curve = :curve
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params={"curve": curve, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        return df["break_prob_5y"].rename("break_prob_5y")
    
    def _expected_constant(self, curve: str, start: pd.Timestamp, end: pd.Timestamp, **kwargs: Any) -> pd.Series:
        """Expected constant in L[1/2, c] complexity."""
        sql = """
        SELECT timestamp, expected_constant
        FROM signals
        WHERE curve = :curve
          AND timestamp BETWEEN :start AND :end
          AND expected_constant IS NOT NULL
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params={"curve": curve, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        return df["expected_constant"].rename("expected_constant")
    
    def _confidence(self, curve: str, start: pd.Timestamp, end: pd.Timestamp, **kwargs: Any) -> pd.Series:
        """Signal confidence score time series."""
        sql = """
        SELECT timestamp, confidence
        FROM signals
        WHERE curve = :curve
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params={"curve": curve, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        return df["confidence"].rename("confidence")
    
    def _signal_count(self, curve: str, start: pd.Timestamp, end: pd.Timestamp, window: str = "1D", **kwargs: Any) -> pd.Series:
        """Count of signals in rolling time window."""
        sql = """
        SELECT timestamp
        FROM signals
        WHERE curve = :curve
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params={"curve": curve, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        return df.resample(window).size().rename("signal_count")
    
    def _constant_trajectory(self, curve: str, start: pd.Timestamp, end: pd.Timestamp, **kwargs: Any) -> pd.DataFrame:
        """
        Time series of expected_constant with confidence bands.
        
        Returns DataFrame with columns: expected_constant, confidence_lower, confidence_upper
        """
        sql = """
        SELECT timestamp, expected_constant, confidence
        FROM signals
        WHERE curve = :curve
          AND timestamp BETWEEN :start AND :end
          AND expected_constant IS NOT NULL
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params={"curve": curve, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        # Compute confidence bands: expected_constant ± confidence * volatility
        # This is a simple heuristic - in practice would use proper Bayesian credible intervals
        df["confidence_lower"] = df["expected_constant"] - (1 - df["confidence"]) * 0.5
        df["confidence_upper"] = df["expected_constant"] + (1 - df["confidence"]) * 0.5
        
        return df[["expected_constant", "confidence_lower", "confidence_upper"]]
    
    def _signal_quality(self, curve: str, start: pd.Timestamp, end: pd.Timestamp, **kwargs: Any) -> pd.DataFrame:
        """
        Signal quality metrics over time.
        
        Returns DataFrame with columns: confidence, evidence_count
        """
        sql = """
        SELECT timestamp, confidence, evidence_ids
        FROM signals
        WHERE curve = :curve
          AND timestamp BETWEEN :start AND :end
        ORDER BY timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, params={"curve": curve, "start": start, "end": end},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        # Parse evidence_ids JSON array to count
        df["evidence_count"] = df["evidence_ids"].apply(
            lambda x: len(x) if isinstance(x, list) else 0
        )
        
        return df[["confidence", "evidence_count"]]
    
    def _hidden_constant_estimate(
        self, 
        curve: str, 
        start: pd.Timestamp, 
        end: pd.Timestamp, 
        market_symbol: str = "BTC-USD",
        **kwargs: Any
    ) -> pd.DataFrame:
        """
        Estimate hidden constant from observed vs theoretical crossover.
        
        This research factor attempts to infer the market-implied break probability
        constant by comparing signal expectations with market price movements.
        
        Methodology:
        1. Join signals with nearest market ticks (BTC-USD)
        2. Compute implied break probability from price reaction to signal updates
        3. Back out the hidden constant from market-implied probability
        
        Returns DataFrame with columns: expected_constant, confidence, hidden_constant_est
        """
        sql = """
        SELECT s.timestamp, s.expected_constant, s.confidence,
               m.last as market_price,
               m.symbol as market_symbol
        FROM signals s
        LEFT JOIN LATERAL (
            SELECT last, symbol
            FROM market_ticks
            WHERE symbol = :market_symbol
              AND timestamp <= s.timestamp
            ORDER BY timestamp DESC
            LIMIT 1
        ) m ON true
        WHERE s.curve = :curve
          AND s.timestamp BETWEEN :start AND :end
          AND s.expected_constant IS NOT NULL
        ORDER BY s.timestamp
        """
        df = pd.read_sql(
            text(sql), self.engine, 
            params={"curve": curve, "start": start, "end": end, "market_symbol": market_symbol},
            index_col="timestamp", parse_dates=["timestamp"]
        )
        
        if df.empty:
            return pd.DataFrame(columns=["expected_constant", "confidence", "market_price", "hidden_constant_est"])
        
        # Estimate hidden constant using market-implied probability
        # This is a simplified heuristic - full implementation would use option pricing
        df["hidden_constant_est"] = self._estimate_hidden_constant(df)
        
        return df[["expected_constant", "confidence", "market_price", "hidden_constant_est"]]
    
    def _estimate_hidden_constant(self, df: pd.DataFrame) -> pd.Series:
        """
        Estimate hidden constant from market data.
        
        This is a placeholder for the actual methodology which would involve:
        1. Computing market-implied break probability from price changes around signal events
        2. Solving for the constant that matches observed market reaction
        3. Using option surfaces if available for more precise estimation
        """
        # Simplified: assume market prices in a risk premium proportional to break prob
        # Hidden constant = expected_constant * (1 + market_adjustment)
        # where market_adjustment is derived from price volatility around signals
        
        if "market_price" not in df.columns or df["market_price"].isna().all():
            return pd.Series(index=df.index, dtype=float)
        
        # Compute returns around signal times
        df = df.copy()
        df["price_change"] = df["market_price"].pct_change()
        
        # Heuristic: larger price drops after high break_prob signals 
        # imply market believes in higher constant
        market_vol = df["price_change"].rolling(5).std()
        base_constant = df["expected_constant"]
        
        # Adjust constant based on market reaction
        # This is a toy model - real implementation needs proper structural estimation
        adjustment = -market_vol * 10  # Negative returns -> higher implied constant
        hidden_est = base_constant * (1 + adjustment)
        
        return hidden_est.clip(lower=0.5, upper=5.0).rename("hidden_constant_est")