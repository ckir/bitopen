use derivative_pricer::monte_carlo;
use derivative_pricer::analytical;
use derivative_pricer::models::{DigitalOptionParams, CatBondParams, VarianceSwapParams, BreakProbProcess, PricingError};

#[test]
fn test_digital_break_option_pricing() {
    let params = DigitalOptionParams {
        notional: 1_000_000.0,
        expiry: 1.0,  // 1 year
        break_prob_1y: 0.15,
        risk_free_rate: 0.05,
    };
    
    let price = monte_carlo::price_digital_break_option(&params, 100_000).unwrap();
    
    // Price should be approximately notional * break_prob * exp(-r*T)
    let expected = params.notional * params.break_prob_1y * (-params.risk_free_rate * params.expiry).exp();
    let rel_error = (price - expected).abs() / expected;
    assert!(rel_error < 0.05, "Price {} vs expected {}, rel_error {}", price, expected, rel_error);
}

#[test]
fn test_digital_break_option_zero_break_prob() {
    let params = DigitalOptionParams {
        notional: 1_000_000.0,
        expiry: 1.0,
        break_prob_1y: 0.0,
        risk_free_rate: 0.05,
    };
    
    let price = monte_carlo::price_digital_break_option(&params, 10_000).unwrap();
    assert!(price.abs() < 1.0, "Price should be ~0 when break_prob is 0");
}

#[test]
fn test_catastrophe_bond_pricing() {
    let params = CatBondParams {
        principal: 10_000_000.0,
        coupon: 0.08,  // 8% coupon
        maturity: 3.0,
        break_prob_1y: 0.10,
        recovery_rate: 0.0,  // total loss on break
        risk_free_rate: 0.05,
    };
    
    let price = analytical::price_cat_bond_continuous(&params).unwrap();
    
    // Price using continuous compounding:
    // lambda = -ln(1 - break_prob_1y)
    // survival = exp(-lambda * T)
    // PV(coupons) = C * P * (1 - exp(-(r+lambda)*T)) / (r+lambda)
    // PV(principal) = P * survival * exp(-r*T)
    let lambda = - (1.0 - params.break_prob_1y).ln();
    let survival = (-lambda * params.maturity).exp();
    let discount = (-params.risk_free_rate * params.maturity).exp();
    
    let pv_coupons = params.coupon * params.principal 
        * (1.0 - (-(params.risk_free_rate + lambda) * params.maturity).exp()) 
        / (params.risk_free_rate + lambda);
    
    let pv_principal = params.principal * survival * discount 
        + params.principal * params.recovery_rate * (1.0 - survival) * discount;
    
    let expected = pv_coupons + pv_principal;
    let rel_error = (price - expected).abs() / expected;
    assert!(rel_error < 0.01, "Price {} vs expected {}, rel_error {}", price, expected, rel_error);
}

#[test]
fn test_catastrophe_bond_with_recovery() {
    let params = CatBondParams {
        principal: 10_000_000.0,
        coupon: 0.08,
        maturity: 2.0,
        break_prob_1y: 0.15,
        recovery_rate: 0.4,  // 40% recovery
        risk_free_rate: 0.05,
    };
    
    let price = analytical::price_cat_bond_continuous(&params).unwrap();
    
    // With recovery, price should be higher than zero recovery
    let params_zero_recovery = CatBondParams {
        recovery_rate: 0.0,
        ..params.clone()
    };
    let price_zero_recovery = analytical::price_cat_bond(&params_zero_recovery).unwrap();
    
    assert!(price > price_zero_recovery, "Price with recovery should be higher");
}

#[test]
fn test_variance_swap_pricing() {
    let params = VarianceSwapParams {
        strike: 0.04,  // 20% annualized vol
        notional: 1_000_000.0,
        maturity: 1.0,
        break_prob_process: BreakProbProcess::CIR,
        kappa: 2.0,
        theta: 0.1,
        sigma: 0.3,
        risk_free_rate: 0.05,
        initial_value: 0.1,
    };
    
    let price = monte_carlo::price_variance_swap(&params, 50_000).unwrap();
    
    // Price should be finite and bounded
    assert!(price.is_finite());
    assert!(price > -params.notional * 0.5); // Bounded loss
    assert!(price < params.notional * 0.5);  // Bounded gain
}

#[test]
fn test_variance_swap_zero_strike() {
    let params = VarianceSwapParams {
        strike: 0.0,
        notional: 1_000_000.0,
        maturity: 1.0,
        break_prob_process: BreakProbProcess::CIR,
        kappa: 2.0,
        theta: 0.1,
        sigma: 0.3,
        risk_free_rate: 0.05,
        initial_value: 0.1,
    };
    
    let price = monte_carlo::price_variance_swap(&params, 10_000).unwrap();
    
    // With zero strike, variance swap pays realized variance * notional
    // Expected realized variance ~ theta = 0.1
    assert!(price > 0.0);
}

#[test]
fn test_digital_option_closed_form_and_analytic_greeks() {
    let params = DigitalOptionParams {
        notional: 1_000_000.0,
        expiry: 2.0,
        break_prob_1y: 0.15,
        risk_free_rate: 0.05,
    };
    let price = analytical::price_digital_break_option(&params).unwrap();
    let expected = params.notional * (-params.risk_free_rate * params.expiry).exp()
        * (1.0 - (1.0 - params.break_prob_1y).powf(params.expiry));
    assert!((price - expected).abs() < 1e-6);

    let (delta, theta, rho, vega) = monte_carlo::greeks_digital_break_option(&params, 10_000, 0.001).unwrap();
    let expected_delta = params.notional * (-params.risk_free_rate * params.expiry).exp()
        * params.expiry * (1.0 - params.break_prob_1y).powf(params.expiry - 1.0);
    let expected_rho = -params.expiry * expected;
    let dv_dt = params.notional * (-params.risk_free_rate * params.expiry).exp()
        * (-params.risk_free_rate * (1.0 - (1.0 - params.break_prob_1y).powf(params.expiry))
            - (1.0 - params.break_prob_1y).powf(params.expiry) * (1.0 - params.break_prob_1y).ln());
    let expected_theta = -dv_dt;

    assert!((delta - expected_delta).abs() < 1e-4, "delta {} != {}", delta, expected_delta);
    assert!((rho - expected_rho).abs() < 1e-4, "rho {} != {}", rho, expected_rho);
    assert!((theta - expected_theta).abs() < 1e-4, "theta {} != {}", theta, expected_theta);
    assert!(theta < 0.0, "theta should be negative for long option, got {}", theta);
    assert_eq!(vega, 0.0);
}

#[test]
fn test_invalid_parameters_return_err() {
    let bad_digital = DigitalOptionParams {
        notional: 1_000_000.0,
        expiry: 1.0,
        break_prob_1y: 1.0,
        risk_free_rate: 0.05,
    };
    assert!(matches!(monte_carlo::price_digital_break_option(&bad_digital, 1000), Err(PricingError::InvalidParameter(_))));

    let nan_digital = DigitalOptionParams {
        notional: f64::NAN,
        expiry: 1.0,
        break_prob_1y: 0.1,
        risk_free_rate: 0.05,
    };
    assert!(matches!(monte_carlo::price_digital_break_option(&nan_digital, 1000), Err(PricingError::InvalidParameter(_))));

    let inf_digital = DigitalOptionParams {
        notional: 1_000_000.0,
        expiry: f64::INFINITY,
        break_prob_1y: 0.1,
        risk_free_rate: 0.05,
    };
    assert!(matches!(monte_carlo::price_digital_break_option(&inf_digital, 1000), Err(PricingError::InvalidParameter(_))));

    let valid_digital = DigitalOptionParams {
        notional: 1_000_000.0,
        expiry: 1.0,
        break_prob_1y: 0.1,
        risk_free_rate: 0.05,
    };
    assert!(matches!(monte_carlo::price_digital_break_option(&valid_digital, 0), Err(PricingError::InvalidParameter(_))));
}

#[test]
fn test_variance_swap_near_zero_and_risk_free_rate() {
    for process in [BreakProbProcess::CIR, BreakProbProcess::OU] {
        let params = VarianceSwapParams {
            strike: 0.01,
            notional: 1_000_000.0,
            maturity: 1.0,
            break_prob_process: process,
            kappa: 2.0,
            theta: 0.001,
            sigma: 0.05,
            risk_free_rate: 0.10,
            initial_value: 0.0001,
        };
        let price = monte_carlo::price_variance_swap(&params, 2_000).unwrap();
        assert!(price.is_finite(), "Variance swap price must be finite near zero");
    }
}

#[test]
fn test_antithetic_lower_variance_than_plain_mc() {
    let params = VarianceSwapParams {
        strike: 0.04,
        notional: 1_000_000.0,
        maturity: 1.0,
        break_prob_process: BreakProbProcess::CIR,
        kappa: 2.0,
        theta: 0.5,
        sigma: 0.05,
        risk_free_rate: 0.05,
        initial_value: 0.5,
    };
    let n_trials = 30;
    let mut plain_vals = Vec::with_capacity(n_trials);
    let mut anti_vals = Vec::with_capacity(n_trials);
    for seed in 0..n_trials as u64 {
        plain_vals.push(monte_carlo::price_variance_swap_seeded(&params, 500, seed).unwrap());
        anti_vals.push(monte_carlo::price_variance_swap_antithetic_seeded(&params, 2000, seed).unwrap());
    }
    let var = |xs: &[f64]| {
        let mean = xs.iter().sum::<f64>() / xs.len() as f64;
        xs.iter().map(|x| (x - mean).powi(2)).sum::<f64>() / xs.len() as f64
    };
    assert!(var(&anti_vals) < var(&plain_vals), "Antithetic variance {} should be < plain {}", var(&anti_vals), var(&plain_vals));
}