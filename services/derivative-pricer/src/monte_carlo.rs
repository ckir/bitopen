use rand::distributions::{Distribution, Standard};
use rand::rngs::StdRng;
use rand::{Rng, SeedableRng};

use crate::models::{
    validate_n_paths, BreakProbProcess, DigitalOptionParams, PricingError, VarianceSwapParams,
};

/// Price a digital break option using Monte Carlo with running-sum accumulator.
pub fn price_digital_break_option(
    params: &DigitalOptionParams,
    n_paths: usize,
) -> Result<f64, PricingError> {
    params.validate()?;
    validate_n_paths(n_paths)?;

    if params.break_prob_1y <= 0.0 {
        return Ok(0.0);
    }

    let lambda = -(1.0 - params.break_prob_1y).ln();
    let discount = (-params.risk_free_rate * params.expiry).exp();
    let mut rng = rand::thread_rng();
    let mut sum_payoffs = 0.0;

    for _ in 0..n_paths {
        let u: f64 = rng.gen::<f64>().max(f64::MIN_POSITIVE);
        let time_to_break = -u.ln() / lambda;
        if time_to_break < params.expiry {
            sum_payoffs += params.notional * discount;
        }
    }

    Ok(sum_payoffs / n_paths as f64)
}

/// Price a digital break option with control variates using running-sum accumulators.
pub fn price_digital_break_option_cv(
    params: &DigitalOptionParams,
    n_paths: usize,
) -> Result<f64, PricingError> {
    params.validate()?;
    validate_n_paths(n_paths)?;

    if params.break_prob_1y <= 0.0 {
        return Ok(0.0);
    }

    let dt = 1.0 / 252.0;
    let n_steps = (params.expiry / dt).ceil() as usize;
    let lambda_0 = -(1.0 - params.break_prob_1y).ln();
    let kappa = 2.0;
    let theta = lambda_0;
    let sigma = 0.5 * lambda_0.sqrt().max(0.01);
    let discount = (-params.risk_free_rate * params.expiry).exp();
    let survival_analytical = (1.0 - params.break_prob_1y).powf(params.expiry);

    let mut rng = rand::thread_rng();
    let mut sum_p = 0.0;
    let mut sum_c = 0.0;
    let mut sum_cc = 0.0;
    let mut sum_pc = 0.0;

    for _ in 0..n_paths {
        let mut lambda = lambda_0;
        let mut broken = false;
        let mut integrated_lambda = 0.0;

        for _ in 0..n_steps {
            let z: f64 = Standard.sample(&mut rng);
            let lambda_pos = lambda.max(0.0);
            lambda = lambda_pos
                + kappa * (theta - lambda_pos) * dt
                + sigma * lambda_pos.sqrt() * dt.sqrt() * z;
            integrated_lambda += lambda_pos * dt;

            let p_break = 1.0 - (-lambda.max(0.0) * dt).exp();
            if rng.gen::<f64>() < p_break {
                broken = true;
                break;
            }
        }

        let p = if broken { params.notional * discount } else { 0.0 };
        let c = (-integrated_lambda).exp() - survival_analytical;
        sum_p += p;
        sum_c += c;
        sum_cc += c * c;
        sum_pc += p * c;
    }

    let n = n_paths as f64;
    let mean_p = sum_p / n;
    let mean_c = sum_c / n;
    let var_c = sum_cc / n - mean_c * mean_c;
    let cov_pc = sum_pc / n - mean_p * mean_c;

    if var_c > 1e-12 {
        Ok(mean_p - (cov_pc / var_c) * mean_c)
    } else {
        Ok(mean_p)
    }
}

fn step_process<R: Rng>(
    params: &VarianceSwapParams,
    x: f64,
    dt: f64,
    z: f64,
    _rng: &mut R,
) -> f64 {
    match params.break_prob_process {
        BreakProbProcess::CIR => {
            let x_pos = x.max(0.0);
            (x_pos
                + params.kappa * (params.theta - x_pos) * dt
                + params.sigma * x_pos.sqrt() * dt.sqrt() * z)
                .max(0.0)
        }
        BreakProbProcess::OU => {
            x + params.kappa * (params.theta - x) * dt + params.sigma * dt.sqrt() * z
        }
        BreakProbProcess::GBM => x * (1.0 + params.kappa * dt + params.sigma * dt.sqrt() * z),
    }
}

fn simulate_variance_swap_with_rng<R: Rng>(
    params: &VarianceSwapParams,
    n_paths: usize,
    antithetic: bool,
    rng: &mut R,
) -> Result<f64, PricingError> {
    params.validate()?;
    validate_n_paths(n_paths)?;

    let dt = 1.0 / 252.0;
    let n_steps = (params.maturity / dt).ceil() as usize;
    let mut sum_payoffs = 0.0;

    if antithetic {
        let pairs = (n_paths / 2).max(1);
        for _ in 0..pairs {
            let zs: Vec<f64> = (0..n_steps).map(|_| Standard.sample(rng)).collect();
            let mut pair_sum = 0.0;
            for sign in [1.0, -1.0] {
                let mut x = params.initial_value;
                let mut sum_sq = 0.0;
                let mut sum = 0.0;
                for &z in &zs {
                    let x_new = step_process(params, x, dt, sign * z, rng);
                    let ret = (x_new - x) / x.abs().max(1e-4);
                    sum += ret;
                    sum_sq += ret * ret;
                    x = x_new;
                }
                let realized_var =
                    (sum_sq - sum * sum / n_steps as f64) / (n_steps as f64 - 1.0).max(1.0) * 252.0;
                pair_sum += params.notional * (realized_var - params.strike);
            }
            sum_payoffs += pair_sum / 2.0;
        }
        let mean_payoff = sum_payoffs / pairs as f64;
        Ok(mean_payoff * (-params.risk_free_rate * params.maturity).exp())
    } else {
        for _ in 0..n_paths {
            let mut x = params.initial_value;
            let mut sum_sq = 0.0;
            let mut sum = 0.0;
            for _ in 0..n_steps {
                let z: f64 = Standard.sample(rng);
                let x_new = step_process(params, x, dt, z, rng);
                let ret = (x_new - x) / x.abs().max(1e-4);
                sum += ret;
                sum_sq += ret * ret;
                x = x_new;
            }
            let realized_var =
                (sum_sq - sum * sum / n_steps as f64) / (n_steps as f64 - 1.0).max(1.0) * 252.0;
            sum_payoffs += params.notional * (realized_var - params.strike);
        }
        let mean_payoff = sum_payoffs / n_paths as f64;
        Ok(mean_payoff * (-params.risk_free_rate * params.maturity).exp())
    }
}

/// Price a variance swap on break probability process.
pub fn price_variance_swap(
    params: &VarianceSwapParams,
    n_paths: usize,
) -> Result<f64, PricingError> {
    let mut rng = rand::thread_rng();
    simulate_variance_swap_with_rng(params, n_paths, false, &mut rng)
}

/// Price a variance swap with antithetic variates.
pub fn price_variance_swap_antithetic(
    params: &VarianceSwapParams,
    n_paths: usize,
) -> Result<f64, PricingError> {
    let mut rng = rand::thread_rng();
    simulate_variance_swap_with_rng(params, n_paths, true, &mut rng)
}

/// Seeded plain MC variance swap for deterministic testing.
pub fn price_variance_swap_seeded(
    params: &VarianceSwapParams,
    n_paths: usize,
    seed: u64,
) -> Result<f64, PricingError> {
    let mut rng = StdRng::seed_from_u64(seed);
    simulate_variance_swap_with_rng(params, n_paths, false, &mut rng)
}

/// Seeded antithetic MC variance swap for deterministic testing.
pub fn price_variance_swap_antithetic_seeded(
    params: &VarianceSwapParams,
    n_paths: usize,
    seed: u64,
) -> Result<f64, PricingError> {
    let mut rng = StdRng::seed_from_u64(seed);
    simulate_variance_swap_with_rng(params, n_paths, true, &mut rng)
}

/// Compute analytic greeks for digital break option:
/// V = N * exp(-r*T) * (1 - (1 - p)^T).
pub fn greeks_digital_break_option(
    params: &DigitalOptionParams,
    _n_paths: usize,
    _bump_size: f64,
) -> Result<(f64, f64, f64, f64), PricingError> {
    params.validate()?;

    let p = params.break_prob_1y;
    let t = params.expiry;
    let r = params.risk_free_rate;
    let n = params.notional;

    let discount = (-r * t).exp();
    let survival = (1.0 - p).powf(t);
    let price = n * discount * (1.0 - survival);

    let delta = n * discount * t * (1.0 - p).powf(t - 1.0);
    let dv_dt = n * discount * (-r * (1.0 - survival) - survival * (1.0 - p).ln());
    let theta = -dv_dt;
    let rho = -t * price;
    let vega = 0.0;

    Ok((delta, theta, rho, vega))
}
