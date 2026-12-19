"""Cryptographic risk factor model and beta estimation."""

import numpy as np
import pandas as pd
import statsmodels.api as sm
from typing import Optional
import structlog

logger = structlog.get_logger()


class CryptographicBetaEstimator:
    """
    Estimate cryptographic beta for assets.
    
    Cryptographic beta = covariance(asset_return, break_prob_change) / var(break_prob_change)
    
    This measures an asset's sensitivity to changes in ECDLP break probability.
    - Positive beta: asset falls when break probability rises (e.g., BTC, ETH)
    - Negative beta: asset rises when break probability rises (e.g., PQC tokens like QRL)
    - Near-zero beta: asset unaffected by crypto risk (e.g., stablecoins)
    """
    
    def __init__(self, window_days: int = 90, min_observations: int = 30):
        self.window_days = window_days
        self.min_observations = min_observations
    
    def estimate(
        self, 
        returns: pd.DataFrame, 
        signals: pd.DataFrame,
        break_prob_col: str = 'break_prob_1y',
        timestamp_col: str = 'timestamp'
    ) -> pd.Series:
        """
        Estimate cryptographic betas for all assets.
        
        Args:
            returns: DataFrame with asset returns (index = dates, columns = assets)
            signals: DataFrame with break probability signals (columns: timestamp, break_prob_1y)
            break_prob_col: Column name for break probability in signals
            timestamp_col: Column name for timestamp in signals
            
        Returns:
            Series of betas indexed by asset name
        """
        # Prepare break probability changes
        signals_sorted = signals.sort_values(timestamp_col).set_index(timestamp_col)
        break_prob = signals_sorted[break_prob_col].resample('1D').last().ffill()
        break_prob_changes = break_prob.diff().dropna()
        
        if len(break_prob_changes) < self.min_observations:
            logger.warning("Insufficient break probability observations", 
                          n_obs=len(break_prob_changes), min_required=self.min_observations)
            return pd.Series(dtype=float)
        
        betas = {}
        
        for asset in returns.columns:
            # Align asset returns with break probability changes
            asset_returns = returns[asset].reindex(break_prob_changes.index)
            
            # Drop NaN values
            aligned = pd.concat([asset_returns, break_prob_changes], axis=1).dropna()
            aligned.columns = ['return', 'break_prob_change']
            
            if len(aligned) < self.min_observations:
                logger.debug("Insufficient aligned observations for asset", 
                           asset=asset, n_obs=len(aligned))
                betas[asset] = 0.0
                continue
            
            # Apply rolling window if we have enough data
            if len(aligned) > self.window_days:
                aligned = aligned.tail(self.window_days)
            
            # OLS regression: return = alpha + beta * break_prob_change + epsilon
            X = sm.add_constant(aligned['break_prob_change'].values)
            y = aligned['return'].values
            
            try:
                model = sm.OLS(y, X).fit()
                beta = model.params[1]  # Coefficient on break_prob_change
                betas[asset] = float(beta)
            except Exception as e:
                logger.warning("Beta estimation failed for asset", asset=asset, error=str(e))
                betas[asset] = 0.0
        
        return pd.Series(betas)
    
    def estimate_rolling(
        self, 
        returns: pd.DataFrame, 
        signals: pd.DataFrame,
        break_prob_col: str = 'break_prob_1y',
        timestamp_col: str = 'timestamp'
    ) -> pd.DataFrame:
        """
        Estimate rolling cryptographic betas over time.
        
        Returns:
            DataFrame with rolling betas (index = dates, columns = assets)
        """
        signals_sorted = signals.sort_values(timestamp_col).set_index(timestamp_col)
        break_prob = signals_sorted[break_prob_col].resample('1D').last().ffill()
        break_prob_changes = break_prob.diff().dropna()
        
        rolling_betas = []
        
        for i in range(self.window_days, len(break_prob_changes)):
            window_end = break_prob_changes.index[i]
            window_start = break_prob_changes.index[i - self.window_days]
            
            window_signals = signals_sorted.loc[window_start:window_end]
            window_returns = returns.loc[window_start:window_end]
            
            if len(window_returns) < self.min_observations:
                continue
            
            betas = self.estimate(window_returns, window_signals.reset_index(), 
                                 break_prob_col, timestamp_col)
            if not betas.empty:
                betas.name = window_end
                rolling_betas.append(betas)
        
        if rolling_betas:
            return pd.DataFrame(rolling_betas)
        return pd.DataFrame()


class CryptographicRiskModel:
    """
    Build factor covariance matrix incorporating cryptographic risk.
    
    The factor model decomposes covariance into:
    - Systematic risk from cryptographic break probability factor
    - Idiosyncratic risk (diagonal)
    
    Factor covariance: B * Var(f) * B' + D
    where B = betas vector, f = break_prob_change factor, D = idiosyncratic variances
    """
    
    def __init__(self, lookback_days: int = 90):
        self.lookback_days = lookback_days
        self.beta_estimator = CryptographicBetaEstimator(window_days=lookback_days)
    
    def estimate_factor_loadings(
        self, 
        returns: pd.DataFrame, 
        signals: pd.DataFrame
    ) -> pd.Series:
        """Regress asset returns on break probability changes."""
        return self.beta_estimator.estimate(returns, signals)
    
    def get_factor_covariance(
        self, 
        returns: pd.DataFrame, 
        betas: pd.Series
    ) -> pd.DataFrame:
        """
        Build factor covariance matrix: B * Var(f) * B' + D
        
        Args:
            returns: Historical returns DataFrame
            betas: Series of cryptographic betas for each asset
            
        Returns:
            Covariance matrix as DataFrame
        """
        # Align betas with returns columns
        common_assets = [a for a in returns.columns if a in betas.index]
        if not common_assets:
            raise ValueError("No common assets between returns and betas")
        
        returns_aligned = returns[common_assets]
        betas_aligned = betas[common_assets]
        
        # Factor variance (variance of break probability changes)
        # We estimate this from the returns index frequency
        # For daily returns, we need the variance of daily break_prob_changes
        # This is a placeholder - in practice would come from signals
        n_periods = len(returns_aligned)
        if n_periods > 1:
            # Approximate: assume break_prob_change has similar scale to returns
            # Use average return variance as proxy for factor variance
            factor_var = returns_aligned.values.var()
        else:
            factor_var = 0.0001
        
        # Factor covariance: B * Var(f) * B'
        B = betas_aligned.values.reshape(-1, 1)
        factor_cov = B @ B.T * factor_var
        
        # Idiosyncratic variances (diagonal)
        idio_var = np.diag((returns_aligned - returns_aligned.mean()).var().values)
        
        # Total covariance
        total_cov = factor_cov + idio_var
        
        return pd.DataFrame(
            total_cov, 
            index=common_assets, 
            columns=common_assets
        )
    
    def get_full_covariance(
        self, 
        returns: pd.DataFrame, 
        signals: pd.DataFrame
    ) -> pd.DataFrame:
        """
        Estimate betas and build full covariance matrix in one call.
        """
        betas = self.estimate_factor_loadings(returns, signals)
        return self.get_factor_covariance(returns, betas)