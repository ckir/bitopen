"""
Risk Factor Library

Provides factors derived from portfolio risk models, cryptographic beta,
and tail risk metrics.
"""

import logging
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)


class RiskFactorLibrary:
    """
    Factor library for risk metrics.
    
    Factors:
    - crypto_beta: Cryptographic beta (sensitivity to break probability)
    - var_95: Value at Risk 95%
    - cvar_95: Conditional Value at Risk 95% (Expected Shortfall)
    - max_drawdown: Maximum drawdown
    - tail_ratio: Tail ratio (95th percentile / 5th percentile)
    - sharpe: Rolling Sharpe ratio
    - sortino: Rolling Sortino ratio
    - calmar: Rolling Calmar ratio
    - correlation_matrix: Rolling correlation matrix
    """
    
    def __init__(self, db_or_engine: Engine | str):
        if isinstance(db_or_engine, Engine):
            self.engine: Engine = db_or_engine
        else:
            self.engine: Engine = create_engine(db_or_engine, pool_pre_ping=True)
        self._factor_methods = {
            "crypto_beta": self._crypto_beta,
            "var_95": self._var_95,
            "cvar_95": self._cvar_95,
            "max_drawdown": self._max_drawdown,
            "tail_ratio": self._tail_ratio,
            "sharpe": self._sharpe,
            "sortino": self._sortino,
            "calmar": self._calmar,
        }
    
    def get_factor(
        self,
        name: str,
        symbol: str,
        start: str | datetime,
        end: str | datetime | None = None,
        **kwargs: Any,
    ) -> pd.Series | pd.DataFrame:
        """Get a risk factor by name."""
        if name not in self._factor_methods:
            available = ", ".join(sorted(self._factor_methods.keys()))
            raise ValueError(f"Unknown factor: {name}. Available: {available}")
        
        if isinstance(start, str):
            start = pd.Timestamp(start)
        if end is None:
            end = pd.Timestamp.now(tz="UTC")
        elif isinstance(end, str):
            end = pd.Timestamp(end)
        
        logger.info(f"Fetching risk factor '{name}' for {symbol} from {start} to {end}")
        return self._factor_methods[name](symbol, start, end, **kwargs)
    
    def list_factors(self) -> list[str]:
        return sorted(self._factor_methods.keys())
    
    # --- Private factor implementations ---
    
    def _crypto_beta(
        self, 
        symbol: str, 
        start: pd.Timestamp, 
        end: pd.Timestamp, 
        curve: str = "secp256k1",
        window: int = 60,
        **kwargs: Any
    ) -> pd.Series:
        """
        Cryptographic beta: sensitivity of asset returns to break probability changes.
        
        Computed via rolling OLS: r_asset = alpha + beta * Δbreak_prob + epsilon
        """
        # Get asset returns
        from research_api.factors.market import MarketFactorLibrary
        market_lib = MarketFactorLibrary(self.engine)
        returns = market_lib.get_factor("returns", symbol, start, end, window="1D")
        
        # Get break probability changes
        from research_api.factors.cryptanalytic import CryptanalyticFactorLibrary
        crypto_lib = CryptanalyticFactorLibrary(self.engine)
        break_prob = crypto_lib.get_factor("break_prob_1y", curve, start, end)
        break_prob = break_prob.resample("1D").last().ffill()
        break_prob_changes = break_prob.diff().dropna()
        
        # Align series
        aligned = pd.concat([returns, break_prob_changes], axis=1, join="inner").dropna()
        aligned.columns = ["returns", "break_prob_change"]
        
        if len(aligned) < window:
            return pd.Series(dtype=float, name="crypto_beta", index=returns.index)
        
        # Rolling OLS
        betas = []
        for i in range(window, len(aligned) + 1):
            window_data = aligned.iloc[i-window:i]
            if len(window_data) < 10:
                betas.append(np.nan)
                continue
            
            X = window_data["break_prob_change"].values
            y = window_data["returns"].values
            
            # Simple OLS: beta = cov(X, y) / var(X)
            x_mean = np.mean(X)
            y_mean = np.mean(y)
            cov = np.mean((X - x_mean) * (y - y_mean))
            var_x = np.mean((X - x_mean) ** 2)
            
            beta = -cov / var_x if var_x > 1e-10 else 0
            betas.append(beta)
        
        result = pd.Series(betas, index=aligned.index[window-1:], name="crypto_beta")
        return result
    
    def _var_95(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 252, **kwargs: Any) -> pd.Series:
        """Rolling 95% Value at Risk (historical)."""
        from research_api.factors.market import MarketFactorLibrary
        market_lib = MarketFactorLibrary(self.engine)
        returns = market_lib.get_factor("returns", symbol, start, end, window="1D")
        
        var = returns.rolling(window=window).quantile(0.05)
        return var.rename("var_95")
    
    def _cvar_95(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 252, **kwargs: Any) -> pd.Series:
        """Rolling 95% Conditional VaR (Expected Shortfall)."""
        from research_api.factors.market import MarketFactorLibrary
        market_lib = MarketFactorLibrary(self.engine)
        returns = market_lib.get_factor("returns", symbol, start, end, window="1D")
        
        def es_95(x: pd.Series) -> float:
            var_95 = x.quantile(0.05)
            return x[x <= var_95].mean() if (x <= var_95).any() else var_95
        
        cvar = returns.rolling(window=window).apply(es_95, raw=False)
        return cvar.rename("cvar_95")
    
    def _max_drawdown(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 252, **kwargs: Any) -> pd.Series:
        """Rolling maximum drawdown."""
        from research_api.factors.market import MarketFactorLibrary
        market_lib = MarketFactorLibrary(self.engine)
        returns = market_lib.get_factor("returns", symbol, start, end, window="1D")
        
        # Compute cumulative returns from log returns
        cum_returns = np.exp(returns.cumsum())
        
        # Rolling max drawdown
        def max_dd(x: pd.Series) -> float:
            peak = x.expanding().max()
            dd = (x - peak) / peak
            return dd.min()
        
        mdd = cum_returns.rolling(window=window).apply(max_dd, raw=False)
        return mdd.rename("max_drawdown")
    
    def _tail_ratio(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 252, **kwargs: Any) -> pd.Series:
        """Rolling tail ratio (95th percentile / 5th percentile of returns)."""
        from research_api.factors.market import MarketFactorLibrary
        market_lib = MarketFactorLibrary(self.engine)
        returns = market_lib.get_factor("returns", symbol, start, end, window="1D")
        
        def tail_ratio(x: pd.Series) -> float:
            p95 = x.quantile(0.95)
            p05 = x.quantile(0.05)
            return p95 / abs(p05) if p05 != 0 else np.nan
        
        tr = returns.rolling(window=window).apply(tail_ratio, raw=False)
        return tr.rename("tail_ratio")
    
    def _sharpe(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 252, risk_free: float = 0.02, **kwargs: Any) -> pd.Series:
        """Rolling Sharpe ratio."""
        from research_api.factors.market import MarketFactorLibrary
        market_lib = MarketFactorLibrary(self.engine)
        returns = market_lib.get_factor("returns", symbol, start, end, window="1D")
        
        excess = returns - risk_free / 252  # Daily risk-free
        sharpe = excess.rolling(window=window).mean() / excess.rolling(window=window).std() * np.sqrt(252)
        return sharpe.rename("sharpe")
    
    def _sortino(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 252, risk_free: float = 0.02, **kwargs: Any) -> pd.Series:
        """Rolling Sortino ratio (downside deviation)."""
        from research_api.factors.market import MarketFactorLibrary
        market_lib = MarketFactorLibrary(self.engine)
        returns = market_lib.get_factor("returns", symbol, start, end, window="1D")
        
        excess = returns - risk_free / 252
        downside = excess[excess < 0]
        
        def sortino(x: pd.Series) -> float:
            downside_dev = np.sqrt(np.mean(np.minimum(x, 0.0) ** 2))
            if downside_dev == 0 or np.isnan(downside_dev):
                return np.nan
            return x.mean() / downside_dev * np.sqrt(252)
        
        sortino = excess.rolling(window=window).apply(sortino, raw=False)
        return sortino.rename("sortino")
    
    def _calmar(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, window: int = 252, **kwargs: Any) -> pd.Series:
        """Rolling Calmar ratio (annual return / max drawdown)."""
        from research_api.factors.market import MarketFactorLibrary
        market_lib = MarketFactorLibrary(self.engine)
        returns = market_lib.get_factor("returns", symbol, start, end, window="1D")
        
        # Annual return
        ann_return = returns.rolling(window=window).mean() * 252
        
        # Max drawdown
        mdd = self._max_drawdown(symbol, start, end, window)
        
        calmar = ann_return / abs(mdd)
        return calmar.rename("calmar")