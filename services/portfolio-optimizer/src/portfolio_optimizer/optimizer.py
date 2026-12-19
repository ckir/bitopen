"""CVaR portfolio optimizer with cryptographic beta constraints."""

import numpy as np
import cvxpy as cp
import structlog
from typing import Optional

logger = structlog.get_logger()


class InfeasibleOptimizationError(Exception):
    """Raised when optimization problem is infeasible."""
    pass


class CVaROptimizer:
    """
    Conditional Value-at-Risk (CVaR) portfolio optimizer.
    
    Minimizes CVaR subject to:
    - Budget constraint (weights sum to 1)
    - Long-only (weights >= 0)
    - Maximum weight per asset
    - Cryptographic beta constraint (portfolio beta <= max_crypto_beta)
    - Minimum expected return constraint
    
    Uses Rockafellar & Uryasev formulation:
    CVaR_α = min_η { η + 1/(1-α) * E[max(-r^T w - η, 0)] }
    """
    
    def __init__(
        self, 
        confidence_level: float = 0.95,
        n_scenarios: int = 10000,
        solver: str = "CLARABEL",
        verbose: bool = False
    ):
        self.alpha = confidence_level
        self.n_scenarios = n_scenarios
        self.solver = solver
        self.verbose = verbose
    
    def optimize(
        self,
        expected_returns: np.ndarray,
        covariance: np.ndarray,
        cryptographic_betas: np.ndarray,
        max_crypto_beta: float,
        max_weight: float = 1.0,
        min_expected_return: float = 0.05,
        allow_short: bool = False,
        scenarios: Optional[np.ndarray] = None,
    ) -> np.ndarray:
        """
        Solve CVaR optimization with cryptographic beta constraint.
        
        Args:
            expected_returns: Expected returns vector (annualized)
            covariance: Covariance matrix (annualized)
            cryptographic_betas: Cryptographic beta for each asset
            max_crypto_beta: Maximum portfolio cryptographic beta
            max_weight: Maximum weight per asset
            min_expected_return: Minimum expected portfolio return
            allow_short: Whether to allow short positions
            
        Returns:
            Optimal portfolio weights
            
        Raises:
            InfeasibleOptimizationError: If constraints are infeasible
        """
        expected_returns = np.asarray(expected_returns, dtype=float)
        covariance = np.asarray(covariance, dtype=float)
        cryptographic_betas = np.asarray(cryptographic_betas, dtype=float)

        n = len(expected_returns)

        if scenarios is None:
            # Generate return scenarios from multivariate normal using local RNG
            rng = np.random.default_rng(42)
            scenarios = rng.multivariate_normal(
                expected_returns / 252,  # daily expected returns
                covariance / 252,        # daily covariance
                self.n_scenarios,
            )
        else:
            scenarios = np.asarray(scenarios, dtype=float)

        n_scenarios = scenarios.shape[0]

        # Variables
        w = cp.Variable(n)           # Portfolio weights
        z = cp.Variable(n_scenarios)  # Auxiliary variables for CVaR
        var = cp.Variable()          # VaR (η in Rockafellar-Uryasev)

        # Objective: Minimize CVaR = η + 1/(1-α) * (1/N) * sum(z_i)
        objective = cp.Minimize(var + 1 / (1 - self.alpha) * cp.sum(z) / n_scenarios)
        
        # Constraints
        constraints = [
            cp.sum(w) == 1,                    # Budget constraint
            w @ expected_returns >= min_expected_return,  # Minimum return
            w @ cryptographic_betas <= max_crypto_beta,   # Cryptographic beta constraint
            z >= -(scenarios @ w) - var,       # CVaR definition: z_i >= -r_i^T w - η
            z >= 0,                            # z_i >= 0
        ]
        
        if allow_short:
            constraints.append(w >= -max_weight)
        else:
            constraints.append(w >= 0)
        
        constraints.append(w <= max_weight)
        
        # Solve
        prob = cp.Problem(objective, constraints)
        
        try:
            prob.solve(solver=self.solver, verbose=self.verbose)
        except cp.SolverError as e:
            logger.error("CVaR optimization solver error", error=str(e))
            raise InfeasibleOptimizationError(f"Solver error: {e}")
        
        if prob.status in ["infeasible", "unbounded"]:
            logger.error("CVaR optimization infeasible", status=prob.status)
            raise InfeasibleOptimizationError(
                f"Optimization infeasible: {prob.status}. "
                f"Constraints may be too restrictive."
            )
        
        if w.value is None:
            logger.error("CVaR optimization failed to produce solution")
            raise InfeasibleOptimizationError("No solution found")
        
        weights = np.array(w.value).flatten()
        
        # Verify constraints
        portfolio_beta = np.dot(weights, cryptographic_betas)
        portfolio_return = np.dot(weights, expected_returns)
        
        logger.info(
            "CVaR optimization completed",
            status=prob.status,
            portfolio_beta=portfolio_beta,
            portfolio_return=portfolio_return,
            cvar=prob.value,
            max_weight=np.max(weights),
            min_weight=np.min(weights),
        )
        
        return weights
    
    def optimize_deterministic(
        self,
        expected_returns: np.ndarray,
        covariance: np.ndarray,
        cryptographic_betas: np.ndarray,
        max_crypto_beta: float,
        max_weight: float = 1.0,
        min_expected_return: float = 0.05,
        allow_short: bool = False,
        risk_aversion: float = 1.0,
    ) -> np.ndarray:
        """
        Deterministic mean-variance optimization with cryptographic beta constraint.
        
        Alternative to scenario-based CVaR, uses analytic mean-variance:
        Max w^T μ - (γ/2) w^T Σ w
        """
        expected_returns = np.asarray(expected_returns, dtype=float)
        covariance = np.asarray(covariance, dtype=float)
        cryptographic_betas = np.asarray(cryptographic_betas, dtype=float)
        n = len(expected_returns)
        
        w = cp.Variable(n)
        
        # Mean-variance objective
        portfolio_return = w @ expected_returns
        portfolio_variance = cp.quad_form(w, covariance)
        
        objective = cp.Maximize(portfolio_return - 0.5 * risk_aversion * portfolio_variance)
        
        constraints = [
            cp.sum(w) == 1,
            w @ expected_returns >= min_expected_return,
            w @ cryptographic_betas <= max_crypto_beta,
            w <= max_weight,
        ]
        
        if allow_short:
            constraints.append(w >= -max_weight)
        else:
            constraints.append(w >= 0)
        
        prob = cp.Problem(objective, constraints)
        
        try:
            prob.solve(solver=self.solver, verbose=self.verbose)
        except cp.SolverError as e:
            raise InfeasibleOptimizationError(f"Solver error: {e}")
        
        if prob.status in ["infeasible", "unbounded"]:
            raise InfeasibleOptimizationError(f"Optimization infeasible: {prob.status}")
        
        if w.value is None:
            raise InfeasibleOptimizationError("No solution found")
        
        return np.array(w.value).flatten()