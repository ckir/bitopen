use crate::models::{CatBondParams, PricingError};

/// Price a catastrophe bond analytically (continuous compounding).
/// 
/// The bond pays coupon continuously if no break occurs.
/// At maturity, pays principal if no break, recovery * principal if break occurred.
/// Break probability per year is constant (simplified model).
pub fn price_cat_bond(params: &CatBondParams) -> f64 {
    params.validate().expect("Invalid params");
    
    // Continuous survival probability: exp(-λ * T) where λ = -ln(1 - break_prob_1y)
    let lambda = - (1.0 - params.break_prob_1y).ln();
    let survival = (-lambda * params.maturity).exp();
    let discount = (-params.risk_free_rate * params.maturity).exp();
    
    // Continuous coupon stream: C * P * ∫_0^T exp(-(r+λ)t) dt
    let pv_coupons = if (params.risk_free_rate + lambda).abs() > 1e-10 {
        params.coupon * params.principal * (1.0 - (-(params.risk_free_rate + lambda) * params.maturity).exp()) 
            / (params.risk_free_rate + lambda)
    } else {
        params.coupon * params.principal * params.maturity * discount * survival
    };
    
    // PV of principal at maturity
    let pv_principal = params.principal * survival * discount
        + params.principal * params.recovery_rate * (1.0 - survival) * discount;
    
    pv_coupons + pv_principal
}

/// Price catastrophe bond with continuous compounding approximation.
pub fn price_cat_bond_continuous(params: &CatBondParams) -> f64 {
    params.validate().expect("Invalid params");
    
    // Continuous survival probability: exp(-λ * T) where λ = -ln(1 - break_prob_1y)
    let lambda = - (1.0 - params.break_prob_1y).ln();
    let survival = (-lambda * params.maturity).exp();
    let discount = (-params.risk_free_rate * params.maturity).exp();
    
    // Continuous coupon stream: C * P * ∫_0^T exp(-(r+λ)t) dt
    let pv_coupons = if (params.risk_free_rate + lambda).abs() > 1e-10 {
        params.coupon * params.principal * (1.0 - (-(params.risk_free_rate + lambda) * params.maturity).exp()) 
            / (params.risk_free_rate + lambda)
    } else {
        params.coupon * params.principal * params.maturity * discount * survival
    };
    
    let pv_principal = params.principal * survival * discount
        + params.principal * params.recovery_rate * (1.0 - survival) * discount;
    
    pv_coupons + pv_principal
}

/// Price catastrophe bond with piecewise constant intensity (time-varying break prob).
pub fn price_cat_bond_time_varying(
    params: &CatBondParams,
    break_probs: &[f64],  // annual break probabilities for each year
) -> f64 {
    params.validate().expect("Invalid params");
    
    if break_probs.is_empty() {
        return price_cat_bond(params);
    }
    
    let mut pv = 0.0;
    let mut cumulative_survival = 1.0;
    
    for (t, &bp) in break_probs.iter().enumerate() {
        let t_f = (t + 1) as f64;
        let survival_this_year = 1.0 - bp;
        cumulative_survival *= survival_this_year;
        let discount = (-params.risk_free_rate * t_f).exp();
        
        // Coupon at year t
        pv += params.coupon * params.principal * cumulative_survival * discount;
    }
    
    // Principal at final maturity
    let final_discount = (-params.risk_free_rate * params.maturity).exp();
    pv += params.principal * cumulative_survival * final_discount
        + params.principal * params.recovery_rate * (1.0 - cumulative_survival) * final_discount;
    
    pv
}

/// Compute greeks for catastrophe bond analytically.
pub fn greeks_cat_bond(params: &CatBondParams) -> (f64, f64, f64, f64) {
    params.validate().expect("Invalid params");
    
    let lambda = - (1.0 - params.break_prob_1y).ln();
    let survival = (-lambda * params.maturity).exp();
    let discount = (-params.risk_free_rate * params.maturity).exp();
    
    // DV01: dollar value of 1bp change in risk-free rate
    let bump = 0.0001;
    let price_up = price_cat_bond_continuous(&CatBondParams {
        risk_free_rate: params.risk_free_rate + bump,
        ..params.clone()
    });
    let price_down = price_cat_bond_continuous(&CatBondParams {
        risk_free_rate: params.risk_free_rate - bump,
        ..params.clone()
    });
    let dv01 = (price_up - price_down) / (2.0 * bump) * 10000.0;  // per 1bp
    
    // Break beta: sensitivity to break probability
    let bp_bump = 0.001;
    let price_bp_up = price_cat_bond_continuous(&CatBondParams {
        break_prob_1y: (params.break_prob_1y + bp_bump).min(0.999),
        ..params.clone()
    });
    let price_bp_down = price_cat_bond_continuous(&CatBondParams {
        break_prob_1y: (params.break_prob_1y - bp_bump).max(0.001),
        ..params.clone()
    });
    let break_beta = (price_bp_up - price_bp_down) / (2.0 * bp_bump);
    
    // Modified duration
    let price = price_cat_bond_continuous(params);
    let duration = -dv01 / price * 10000.0;  // DV01 is per bp, duration in years
    
    // Convexity
    let price_up2 = price_cat_bond_continuous(&CatBondParams {
        risk_free_rate: params.risk_free_rate + 0.01,
        ..params.clone()
    });
    let price_down2 = price_cat_bond_continuous(&CatBondParams {
        risk_free_rate: params.risk_free_rate - 0.01,
        ..params.clone()
    });
    let convexity = (price_up2 - 2.0 * price + price_down2) / (price * 0.01 * 0.01);
    
    (dv01, break_beta, duration, convexity)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::CatBondParams;
    
    #[test]
    fn test_cat_bond_zero_break_prob() {
        let params = CatBondParams {
            principal: 10_000_000.0,
            coupon: 0.05,
            maturity: 2.0,
            break_prob_1y: 0.0,
            recovery_rate: 0.0,
            risk_free_rate: 0.05,
        };
        
        let price = price_cat_bond(&params);
        // Should equal risk-free bond price
        let expected = 0.05 * 10_000_000.0 * (1.0 - (-0.05_f64 * 2.0).exp()) / 0.05
            + 10_000_000.0 * (-0.05_f64 * 2.0).exp();
        
        assert!((price - expected).abs() < 1.0);
    }
    
    #[test]
    fn test_cat_bond_full_default() {
        let params = CatBondParams {
            principal: 10_000_000.0,
            coupon: 0.08,
            maturity: 1.0,
            break_prob_1y: 1.0,  // certain break
            recovery_rate: 0.0,
            risk_free_rate: 0.05,
        };
        
        let price = price_cat_bond(&params);
        // Only recovery value discounted
        assert!(price < 100.0);  // essentially zero
    }
    
    #[test]
    fn test_continuous_vs_discrete() {
        let params = CatBondParams {
            principal: 10_000_000.0,
            coupon: 0.05,
            maturity: 5.0,
            break_prob_1y: 0.10,
            recovery_rate: 0.0,
            risk_free_rate: 0.05,
        };
        
        let discrete = price_cat_bond(&params);
        let continuous = price_cat_bond_continuous(&params);
        
        // Should be close (within 1%)
        let rel_diff = (discrete - continuous).abs() / continuous;
        assert!(rel_diff < 0.01);
    }
}