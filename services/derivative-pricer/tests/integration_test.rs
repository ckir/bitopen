use derivative_pricer::monte_carlo;
use derivative_pricer::analytical;
use derivative_pricer::models::{DigitalOptionParams, CatBondParams, VarianceSwapParams, BreakProbProcess};

#[test]
fn test_digital_break_option_pricing() {
    let params = DigitalOptionParams {
        notional: 1_000_000.0,
        expiry: 1.0,  // 1 year
        break_prob_1y: 0.15,
        risk_free_rate: 0.05,
    };
    
    let price = monte_carlo::price_digital_break_option(&params, 100_000);
    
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
    
    let price = monte_carlo::price_digital_break_option(&params, 10_000);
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
    
    let price = analytical::price_cat_bond(&params);
    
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
    
    let price = analytical::price_cat_bond(&params);
    
    // With recovery, price should be higher than zero recovery
    let params_zero_recovery = CatBondParams {
        recovery_rate: 0.0,
        ..params.clone()
    };
    let price_zero_recovery = analytical::price_cat_bond(&params_zero_recovery);
    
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
    };
    
    let price = monte_carlo::price_variance_swap(&params, 50_000);
    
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
    };
    
    let price = monte_carlo::price_variance_swap(&params, 10_000);
    
    // With zero strike, variance swap pays realized variance * notional
    // Expected realized variance ~ theta = 0.1
    assert!(price > 0.0);
}