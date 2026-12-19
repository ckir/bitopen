use crate::models::{CatBondParams, DigitalOptionParams, PricingError};

/// Price a digital break option analytically (closed form).
pub fn price_digital_break_option(params: &DigitalOptionParams) -> Result<f64, PricingError> {
    params.validate()?;
    let survival = (1.0 - params.break_prob_1y).powf(params.expiry);
    let discount = (-params.risk_free_rate * params.expiry).exp();
    Ok(params.notional * discount * (1.0 - survival))
}

/// Price a catastrophe bond analytically with discrete annual coupons.
pub fn price_cat_bond(params: &CatBondParams) -> Result<f64, PricingError> {
    params.validate()?;

    let lambda = -(1.0 - params.break_prob_1y).ln();
    let survival = (-lambda * params.maturity).exp();
    let discount = (-params.risk_free_rate * params.maturity).exp();

    let n_full_years = params.maturity.floor() as usize;
    let mut pv_coupons = 0.0;
    for t in 1..=n_full_years {
        let t_f = t as f64;
        pv_coupons += params.coupon
            * params.principal
            * (-(params.risk_free_rate + lambda) * t_f).exp();
    }
    let frac = params.maturity - n_full_years as f64;
    if frac > 1e-12 {
        pv_coupons += frac * params.coupon * params.principal * survival * discount;
    }

    let pv_principal = params.principal * survival * discount
        + params.principal * params.recovery_rate * (1.0 - survival) * discount;

    Ok(pv_coupons + pv_principal)
}

/// Price catastrophe bond with continuous compounding approximation.
pub fn price_cat_bond_continuous(params: &CatBondParams) -> Result<f64, PricingError> {
    params.validate()?;

    let lambda = -(1.0 - params.break_prob_1y).ln();
    let survival = (-lambda * params.maturity).exp();
    let discount = (-params.risk_free_rate * params.maturity).exp();

    // Continuous coupon stream: C * P * ∫_0^T exp(-(r+λ)t) dt
    let pv_coupons = if (params.risk_free_rate + lambda).abs() > 1e-10 {
        params.coupon * params.principal * (1.0 - (-(params.risk_free_rate + lambda) * params.maturity).exp())
            / (params.risk_free_rate + lambda)
    } else {
        params.coupon * params.principal * params.maturity
    };

    let pv_principal = params.principal * survival * discount
        + params.principal * params.recovery_rate * (1.0 - survival) * discount;

    Ok(pv_coupons + pv_principal)
}

/// Price catastrophe bond with piecewise constant intensity (time-varying break prob).
pub fn price_cat_bond_time_varying(
    params: &CatBondParams,
    break_probs: &[f64],
) -> Result<f64, PricingError> {
    params.validate()?;

    if break_probs.is_empty() {
        return price_cat_bond(params);
    }

    let mut pv = 0.0;
    let mut cumulative_survival = 1.0;

    for (t, &bp) in break_probs.iter().enumerate() {
        if !bp.is_finite() || bp < 0.0 || bp >= 1.0 {
            return Err(PricingError::InvalidParameter(
                "Annual break probability must be finite and in [0, 1)".into(),
            ));
        }
        let t_f = (t + 1) as f64;
        cumulative_survival *= 1.0 - bp;
        let discount = (-params.risk_free_rate * t_f).exp();
        pv += params.coupon * params.principal * cumulative_survival * discount;
    }

    let final_discount = (-params.risk_free_rate * params.maturity).exp();
    pv += params.principal * cumulative_survival * final_discount
        + params.principal * params.recovery_rate * (1.0 - cumulative_survival) * final_discount;

    Ok(pv)
}

/// Compute greeks for catastrophe bond analytically.
pub fn greeks_cat_bond(params: &CatBondParams) -> Result<(f64, f64, f64, f64), PricingError> {
    params.validate()?;

    // DV01: dollar value of 1bp increase in risk-free rate (positive for long bond)
    let bump = 0.0001;
    let price_up = price_cat_bond_continuous(&CatBondParams {
        risk_free_rate: params.risk_free_rate + bump,
        ..params.clone()
    })?;
    let price_down = price_cat_bond_continuous(&CatBondParams {
        risk_free_rate: params.risk_free_rate - bump,
        ..params.clone()
    })?;
    let dv01 = -(price_up - price_down) / (2.0 * bump) * 1e-4;

    // Break beta: sensitivity to break probability
    let bp_bump = 0.001;
    let bp_hi = (params.break_prob_1y + bp_bump).min(0.999);
    let bp_lo = (params.break_prob_1y - bp_bump).max(0.0);
    let price_bp_up = price_cat_bond_continuous(&CatBondParams {
        break_prob_1y: bp_hi,
        ..params.clone()
    })?;
    let price_bp_down = price_cat_bond_continuous(&CatBondParams {
        break_prob_1y: bp_lo,
        ..params.clone()
    })?;
    let break_beta = if (bp_hi - bp_lo).abs() > 1e-12 {
        (price_bp_up - price_bp_down) / (bp_hi - bp_lo)
    } else {
        0.0
    };

    // Modified duration (years)
    let price = price_cat_bond_continuous(params)?;
    let duration = dv01 * 10000.0 / price;

    // Convexity
    let price_up2 = price_cat_bond_continuous(&CatBondParams {
        risk_free_rate: params.risk_free_rate + 0.01,
        ..params.clone()
    })?;
    let price_down2 = price_cat_bond_continuous(&CatBondParams {
        risk_free_rate: params.risk_free_rate - 0.01,
        ..params.clone()
    })?;
    let convexity = (price_up2 - 2.0 * price + price_down2) / (price * 0.01 * 0.01);

    Ok((dv01, break_beta, duration, convexity))
}

/// Covered interest parity forward for PQC/BTC migration ratio.
pub fn migration_forward(
    spot_ratio: f64,
    r_pqc: f64,
    r_btc: f64,
    t: f64,
) -> Result<f64, PricingError> {
    if !spot_ratio.is_finite() || spot_ratio <= 0.0 {
        return Err(PricingError::InvalidParameter("spot_ratio must be finite and positive".into()));
    }
    if !r_pqc.is_finite() || !r_btc.is_finite() {
        return Err(PricingError::InvalidParameter("rates must be finite".into()));
    }
    if !t.is_finite() || t < 0.0 {
        return Err(PricingError::InvalidParameter("T must be finite and non-negative".into()));
    }
    Ok(spot_ratio * ((r_pqc - r_btc) * t).exp())
}

/// Scenario shock on a catastrophe bond: returns (base_price, shocked_price, pnl).
pub fn scenario_shock(
    params: &CatBondParams,
    break_prob_shock: f64,
    rate_shock: f64,
) -> Result<(f64, f64, f64), PricingError> {
    params.validate()?;
    if !break_prob_shock.is_finite() || !rate_shock.is_finite() {
        return Err(PricingError::InvalidParameter("shocks must be finite".into()));
    }
    let base_price = price_cat_bond(params)?;
    let shocked_params = CatBondParams {
        break_prob_1y: (params.break_prob_1y + break_prob_shock).clamp(0.0, 0.999999),
        risk_free_rate: params.risk_free_rate + rate_shock,
        ..params.clone()
    };
    let shocked_price = price_cat_bond(&shocked_params)?;
    Ok((base_price, shocked_price, shocked_price - base_price))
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
        
        let price = price_cat_bond(&params).unwrap();
        // Should equal risk-free bond price (discrete annual coupons)
        let expected = 0.05 * 10_000_000.0 * ((-0.05_f64 * 1.0).exp() + (-0.05_f64 * 2.0).exp())
            + 10_000_000.0 * (-0.05_f64 * 2.0).exp();
        
        assert!((price - expected).abs() < 1.0);
    }
    
    #[test]
    fn test_cat_bond_full_default_rejected() {
        let params = CatBondParams {
            principal: 10_000_000.0,
            coupon: 0.08,
            maturity: 1.0,
            break_prob_1y: 1.0,  // certain break -> invalid
            recovery_rate: 0.0,
            risk_free_rate: 0.05,
        };
        
        assert!(matches!(price_cat_bond(&params), Err(PricingError::InvalidParameter(_))));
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
        
        let discrete = price_cat_bond(&params).unwrap();
        let continuous = price_cat_bond_continuous(&params).unwrap();
        
        // Should be close (within 5%) but strictly different
        assert!((discrete - continuous).abs() > 1.0, "Discrete and continuous prices should differ");
        let rel_diff = (discrete - continuous).abs() / continuous;
        assert!(rel_diff < 0.05);
    }

    #[test]
    fn test_cat_bond_zero_coupon_zero_break_duration_and_dv01() {
        let params = CatBondParams {
            principal: 10_000_000.0,
            coupon: 0.0,
            maturity: 3.0,
            break_prob_1y: 0.0,
            recovery_rate: 0.0,
            risk_free_rate: 0.05,
        };
        let price = price_cat_bond_continuous(&params).unwrap();
        let (dv01, _break_beta, duration, _convexity) = greeks_cat_bond(&params).unwrap();
        assert!((duration - params.maturity).abs() < 1e-6, "duration {} != {}", duration, params.maturity);
        let expected_dv01 = price * params.maturity * 1e-4;
        assert!((dv01 - expected_dv01).abs() / expected_dv01 < 1e-5, "dv01 {} != {}", dv01, expected_dv01);
    }
}