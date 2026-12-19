use serde::{Deserialize, Serialize};
use thiserror::Error;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub enum BreakProbProcess {
    CIR,      // Cox-Ingersoll-Ross: mean-reverting square-root
    OU,       // Ornstein-Uhlenbeck: mean-reverting Gaussian
    GBM,      // Geometric Brownian Motion
}

impl Default for BreakProbProcess {
    fn default() -> Self {
        BreakProbProcess::CIR
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DigitalOptionParams {
    pub notional: f64,
    pub expiry: f64,  // years
    pub break_prob_1y: f64,
    pub risk_free_rate: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CatBondParams {
    pub principal: f64,
    pub coupon: f64,
    pub maturity: f64,
    pub break_prob_1y: f64,
    pub recovery_rate: f64,
    pub risk_free_rate: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct VarianceSwapParams {
    pub strike: f64,
    pub notional: f64,
    pub maturity: f64,
    pub break_prob_process: BreakProbProcess,
    pub kappa: f64,    // mean reversion speed
    pub theta: f64,    // long-term mean
    pub sigma: f64,    // vol of vol
    pub risk_free_rate: f64,
    pub initial_value: f64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GreeksDigitalOption {
    pub delta: f64,   // dPrice/dBreakProb
    pub theta: f64,   // dPrice/dTime
    pub rho: f64,     // dPrice/dRate
    pub vega: f64,    // dPrice/dVol (if applicable)
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct GreeksCatBond {
    pub dv01: f64,        // dollar value of 1bp rate change
    pub break_beta: f64,  // dPrice/dBreakProb
    pub duration: f64,    // modified duration
    pub convexity: f64,   // convexity
}

#[derive(Error, Debug)]
pub enum PricingError {
    #[error("Invalid parameter: {0}")]
    InvalidParameter(String),
    #[error("Monte Carlo simulation failed: {0}")]
    MonteCarloError(String),
    #[error("Analytical solution not available for this configuration")]
    NoAnalyticalSolution,
}

pub const MAX_PATHS: usize = 10_000_000;

pub fn validate_n_paths(n_paths: usize) -> Result<(), PricingError> {
    if n_paths == 0 || n_paths > MAX_PATHS {
        return Err(PricingError::InvalidParameter(format!(
            "n_paths must be in 1..={}",
            MAX_PATHS
        )));
    }
    Ok(())
}

impl DigitalOptionParams {
    pub fn validate(&self) -> Result<(), PricingError> {
        if !self.notional.is_finite() || self.notional <= 0.0 {
            return Err(PricingError::InvalidParameter("Notional must be finite and positive".into()));
        }
        if !self.expiry.is_finite() || self.expiry <= 0.0 {
            return Err(PricingError::InvalidParameter("Expiry must be finite and positive".into()));
        }
        if !self.break_prob_1y.is_finite() || self.break_prob_1y < 0.0 || self.break_prob_1y >= 1.0 {
            return Err(PricingError::InvalidParameter("Break probability must be finite and in [0, 1)".into()));
        }
        if !self.risk_free_rate.is_finite() || self.risk_free_rate < -0.1 || self.risk_free_rate > 1.0 {
            return Err(PricingError::InvalidParameter("Risk-free rate out of reasonable range".into()));
        }
        Ok(())
    }
}

impl CatBondParams {
    pub fn validate(&self) -> Result<(), PricingError> {
        if !self.principal.is_finite() || self.principal <= 0.0 {
            return Err(PricingError::InvalidParameter("Principal must be finite and positive".into()));
        }
        if !self.maturity.is_finite() || self.maturity <= 0.0 {
            return Err(PricingError::InvalidParameter("Maturity must be finite and positive".into()));
        }
        if !self.break_prob_1y.is_finite() || self.break_prob_1y < 0.0 || self.break_prob_1y >= 1.0 {
            return Err(PricingError::InvalidParameter("Break probability must be finite and in [0, 1)".into()));
        }
        if !self.recovery_rate.is_finite() || !(0.0..=1.0).contains(&self.recovery_rate) {
            return Err(PricingError::InvalidParameter("Recovery rate must be finite and in [0,1]".into()));
        }
        if !self.coupon.is_finite() || self.coupon < 0.0 || self.coupon > 1.0 {
            return Err(PricingError::InvalidParameter("Coupon out of reasonable range".into()));
        }
        if !self.risk_free_rate.is_finite() || self.risk_free_rate < -0.1 || self.risk_free_rate > 1.0 {
            return Err(PricingError::InvalidParameter("Risk-free rate out of reasonable range".into()));
        }
        Ok(())
    }
}

impl VarianceSwapParams {
    pub fn validate(&self) -> Result<(), PricingError> {
        if !self.strike.is_finite() {
            return Err(PricingError::InvalidParameter("Strike must be finite".into()));
        }
        if !self.notional.is_finite() || self.notional <= 0.0 {
            return Err(PricingError::InvalidParameter("Notional must be finite and positive".into()));
        }
        if !self.maturity.is_finite() || self.maturity <= 0.0 {
            return Err(PricingError::InvalidParameter("Maturity must be finite and positive".into()));
        }
        if !self.kappa.is_finite() || self.kappa <= 0.0 {
            return Err(PricingError::InvalidParameter("Kappa must be finite and positive".into()));
        }
        if !self.theta.is_finite() {
            return Err(PricingError::InvalidParameter("Theta must be finite".into()));
        }
        if !self.sigma.is_finite() || self.sigma < 0.0 {
            return Err(PricingError::InvalidParameter("Sigma must be finite and non-negative".into()));
        }
        if !self.risk_free_rate.is_finite() || self.risk_free_rate < -0.1 || self.risk_free_rate > 1.0 {
            return Err(PricingError::InvalidParameter("Risk-free rate out of reasonable range".into()));
        }
        if !self.initial_value.is_finite() {
            return Err(PricingError::InvalidParameter("Initial value must be finite".into()));
        }
        Ok(())
    }
}