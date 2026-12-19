use rand::distributions::{Distribution, Standard};
use rand::Rng;

use crate::models::{DigitalOptionParams, VarianceSwapParams, BreakProbProcess, PricingError};

/// Price a digital break option using Monte Carlo.
/// 
/// The option pays `notional` if a cryptographic break occurs before expiry, 0 otherwise.
/// Break is modeled as a Poisson process with constant intensity.
pub fn price_digital_break_option(params: &DigitalOptionParams, n_paths: usize) -> f64 {
    params.validate().expect("Invalid params");
    
    // Handle zero break probability
    if params.break_prob_1y <= 0.0 {
        return 0.0;
    }
    
    // Constant intensity: lambda = -ln(1 - break_prob_1y)
    let lambda = - (1.0 - params.break_prob_1y).ln();
    
    let mut payoffs = Vec::with_capacity(n_paths);
    let mut rng = rand::thread_rng();
    
    for _ in 0..n_paths {
        // Simulate time to break using exponential distribution
        // Time to break ~ Exponential(lambda)
        let u: f64 = rng.gen();
        let time_to_break = -u.ln() / lambda;
        
        let broken = time_to_break < params.expiry;
        
        let payoff = if broken { params.notional } else { 0.0 };
        payoffs.push(payoff * (-params.risk_free_rate * params.expiry).exp());
    }
    
    payoffs.iter().sum::<f64>() / n_paths as f64
}

/// Price a digital break option with control variates for variance reduction.
pub fn price_digital_break_option_cv(params: &DigitalOptionParams, n_paths: usize) -> f64 {
    params.validate().expect("Invalid params");
    
    let dt = 1.0 / 252.0;
    let n_steps = (params.expiry / dt).ceil() as usize;
    let lambda_0 = - (1.0 - params.break_prob_1y).ln();
    let kappa = 2.0;
    let theta = lambda_0;
    let sigma = 0.5 * lambda_0.sqrt().max(0.01);
    
    let mut payoffs = Vec::with_capacity(n_paths);
    let mut control_payoffs = Vec::with_capacity(n_paths);
    let mut rng = rand::thread_rng();
    
    for _ in 0..n_paths {
        let mut lambda = lambda_0;
        let mut broken = false;
        let mut integrated_lambda = 0.0;
        
        for _ in 0..n_steps {
            let z: f64 = Standard.sample(&mut rng);
            let lambda_pos = lambda.max(0.0);
            lambda = lambda_pos + kappa * (theta - lambda_pos) * dt 
                     + sigma * lambda_pos.sqrt() * dt.sqrt() * z;
            
            integrated_lambda += lambda_pos * dt;
            
            let p_break = 1.0 - (-lambda * dt).exp();
            if rng.gen::<f64>() < p_break {
                broken = true;
                break;
            }
        }
        
        let payoff = if broken { params.notional } else { 0.0 };
        let discounted_payoff = payoff * (-params.risk_free_rate * params.expiry).exp();
        
        // Control variate: exp(-∫λ dt) - survival probability under constant intensity
        let survival_mc = (-integrated_lambda).exp();
        let survival_analytical = (1.0 - params.break_prob_1y);
        let control = survival_mc - survival_analytical;
        
        payoffs.push(discounted_payoff);
        control_payoffs.push(control);
    }
    
    // Control variate adjustment
    let mean_payoff = payoffs.iter().sum::<f64>() / n_paths as f64;
    let mean_control = control_payoffs.iter().sum::<f64>() / n_paths as f64;
    let cov = payoffs.iter().zip(control_payoffs.iter())
        .map(|(p, c)| (p - mean_payoff) * (c - mean_control))
        .sum::<f64>() / n_paths as f64;
    let var_control = control_payoffs.iter()
        .map(|c| (c - mean_control).powi(2))
        .sum::<f64>() / n_paths as f64;
    
    if var_control > 1e-12 {
        let beta = cov / var_control;
        mean_payoff - beta * mean_control
    } else {
        mean_payoff
    }
}

/// Price a variance swap on break probability process.
/// 
/// Payoff = notional * (realized_variance - strike)
/// Realized variance is computed from the break probability (or intensity) process.
pub fn price_variance_swap(params: &VarianceSwapParams, n_paths: usize) -> f64 {
    params.validate().expect("Invalid params");
    
    let dt = 1.0 / 252.0;
    let n_steps = (params.maturity / dt).ceil() as usize;
    let n_paths = n_paths.max(1000);
    
    let mut payoffs = Vec::with_capacity(n_paths);
    let mut rng = rand::thread_rng();
    
    for _ in 0..n_paths {
        let mut x = params.theta;  // start at long-term mean
        let mut sum_sq = 0.0;
        let mut sum = 0.0;
        
        for _ in 0..n_steps {
            let z: f64 = Standard.sample(&mut rng);
            
            let x_new = match params.break_prob_process {
                BreakProbProcess::CIR => {
                    let x_pos = x.max(0.0);
                    x_pos + params.kappa * (params.theta - x_pos) * dt 
                        + params.sigma * x_pos.sqrt() * dt.sqrt() * z
                }
                BreakProbProcess::OU => {
                    x + params.kappa * (params.theta - x) * dt 
                        + params.sigma * dt.sqrt() * z
                }
                BreakProbProcess::GBM => {
                    x * (1.0 + params.kappa * dt + params.sigma * dt.sqrt() * z)
                }
            };
            
            let ret = (x_new - x) / x.max(1e-10);
            sum += ret;
            sum_sq += ret * ret;
            x = x_new;
        }
        
        let realized_var = (sum_sq - sum * sum / n_steps as f64) / (n_steps as f64 - 1.0).max(1.0) * 252.0;
        let payoff = params.notional * (realized_var - params.strike);
        payoffs.push(payoff);
    }
    
    let mean_payoff = payoffs.iter().sum::<f64>() / n_paths as f64;
    mean_payoff * (-0.05 * params.maturity).exp()  // discount at 5% (should be param)
}

/// Price variance swap with antithetic variates.
pub fn price_variance_swap_antithetic(params: &VarianceSwapParams, n_paths: usize) -> f64 {
    params.validate().expect("Invalid params");
    
    let n_paths = n_paths / 2 * 2;  // ensure even
    let dt = 1.0 / 252.0;
    let n_steps = (params.maturity / dt).ceil() as usize;
    
    let mut payoffs = Vec::with_capacity(n_paths);
    let mut rng = rand::thread_rng();
    
    for _ in 0..n_paths/2 {
        let mut path_payoffs = [0.0; 2];
        
        for path_idx in 0..2 {
            let mut x = params.theta;
            let mut sum_sq = 0.0;
            let mut sum = 0.0;
            
            for _ in 0..n_steps {
                let z: f64 = Standard.sample(&mut rng);
                let z_use = if path_idx == 0 { z } else { -z };  // antithetic
                
                let x_new = match params.break_prob_process {
                    BreakProbProcess::CIR => {
                        let x_pos = x.max(0.0);
                        x_pos + params.kappa * (params.theta - x_pos) * dt 
                            + params.sigma * x_pos.sqrt() * dt.sqrt() * z_use
                    }
                    BreakProbProcess::OU => {
                        x + params.kappa * (params.theta - x) * dt 
                            + params.sigma * dt.sqrt() * z_use
                    }
                    BreakProbProcess::GBM => {
                        x * (1.0 + params.kappa * dt + params.sigma * dt.sqrt() * z_use)
                    }
                };
                
                let ret = (x_new - x) / x.max(1e-10);
                sum += ret;
                sum_sq += ret * ret;
                x = x_new;
            }
            
            let realized_var = (sum_sq - sum * sum / n_steps as f64) / (n_steps as f64 - 1.0).max(1.0) * 252.0;
            path_payoffs[path_idx] = params.notional * (realized_var - params.strike);
        }
        
        payoffs.push((path_payoffs[0] + path_payoffs[1]) / 2.0);
    }
    
    let mean_payoff = payoffs.iter().sum::<f64>() / payoffs.len() as f64;
    mean_payoff * (-0.05 * params.maturity).exp()
}

/// Compute greeks for digital break option using finite differences.
pub fn greeks_digital_break_option(
    params: &DigitalOptionParams,
    n_paths: usize,
    bump_size: f64,
) -> (f64, f64, f64, f64) {
    let base_price = price_digital_break_option(params, n_paths);
    
    // Delta: bump break probability
    let mut params_bump = params.clone();
    params_bump.break_prob_1y = (params.break_prob_1y + bump_size).min(0.999);
    let price_up = price_digital_break_option(&params_bump, n_paths);
    
    params_bump.break_prob_1y = (params.break_prob_1y - bump_size).max(0.001);
    let price_down = price_digital_break_option(&params_bump, n_paths);
    
    let delta = (price_up - price_down) / (2.0 * bump_size);
    
    // Theta: bump time to expiry
    let mut params_bump = params.clone();
    params_bump.expiry += bump_size / 252.0;  // 1 day
    let price_theta = price_digital_break_option(&params_bump, n_paths);
    let theta = (price_theta - base_price) / (bump_size / 252.0);
    
    // Rho: bump risk-free rate
    let mut params_bump = params.clone();
    params_bump.risk_free_rate += bump_size;
    let price_rho_up = price_digital_break_option(&params_bump, n_paths);
    
    params_bump.risk_free_rate -= 2.0 * bump_size;
    let price_rho_down = price_digital_break_option(&params_bump, n_paths);
    
    let rho = (price_rho_up - price_rho_down) / (2.0 * bump_size);
    
    // Vega: not directly applicable for digital option without vol param
    let vega = 0.0;
    
    (delta, theta, rho, vega)
}