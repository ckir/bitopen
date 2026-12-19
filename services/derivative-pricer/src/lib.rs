pub mod models;
pub mod monte_carlo;
pub mod analytical;

use pyo3::prelude::*;
use pyo3::wrap_pyfunction;

use crate::models::{
    DigitalOptionParams, CatBondParams, VarianceSwapParams, BreakProbProcess, PricingError,
};
use crate::monte_carlo::{
    price_digital_break_option, price_variance_swap, greeks_digital_break_option,
};
use crate::analytical::{price_cat_bond, greeks_cat_bond};

/// Python wrapper for digital break option pricing.
#[pyfunction]
#[pyo3(name = "price_digital_break_option", signature = (notional, expiry, break_prob_1y, risk_free_rate, n_paths = 100_000))]
fn price_digital_break_option_py(
    notional: f64,
    expiry: f64,
    break_prob_1y: f64,
    risk_free_rate: f64,
    n_paths: usize,
) -> PyResult<f64> {
    let params = DigitalOptionParams {
        notional,
        expiry,
        break_prob_1y,
        risk_free_rate,
    };
    
    params.validate()
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    
    let price = price_digital_break_option(&params, n_paths);
    Ok(price)
}

/// Python wrapper for catastrophe bond pricing.
#[pyfunction]
#[pyo3(name = "price_cat_bond", signature = (principal, coupon, maturity, break_prob_1y, recovery_rate, risk_free_rate))]
fn price_cat_bond_py(
    principal: f64,
    coupon: f64,
    maturity: f64,
    break_prob_1y: f64,
    recovery_rate: f64,
    risk_free_rate: f64,
) -> PyResult<f64> {
    let params = CatBondParams {
        principal,
        coupon,
        maturity,
        break_prob_1y,
        recovery_rate,
        risk_free_rate,
    };
    
    params.validate()
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    
    let price = price_cat_bond(&params);
    Ok(price)
}

/// Python wrapper for variance swap pricing.
#[pyfunction]
#[pyo3(name = "price_variance_swap", signature = (strike, notional, maturity, break_prob_process = "CIR", kappa = 2.0, theta = 0.1, sigma = 0.3, n_paths = 50_000))]
fn price_variance_swap_py(
    strike: f64,
    notional: f64,
    maturity: f64,
    break_prob_process: &str,
    kappa: f64,
    theta: f64,
    sigma: f64,
    n_paths: usize,
) -> PyResult<f64> {
    let process = match break_prob_process.to_uppercase().as_str() {
        "CIR" => BreakProbProcess::CIR,
        "OU" => BreakProbProcess::OU,
        "GBM" => BreakProbProcess::GBM,
        _ => return Err(PyErr::new::<pyo3::exceptions::PyValueError, _>(
            format!("Unknown process: {}", break_prob_process)
        )),
    };
    
    let params = VarianceSwapParams {
        strike,
        notional,
        maturity,
        break_prob_process: process,
        kappa,
        theta,
        sigma,
    };
    
    params.validate()
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    
    let price = price_variance_swap(&params, n_paths);
    Ok(price)
}

use pyo3::types::PyDict;

/// Python wrapper for digital option greeks - returns dict.
#[pyfunction]
#[pyo3(name = "greeks_digital_break_option", signature = (notional, expiry, break_prob_1y, risk_free_rate, n_paths = 20_000, bump_size = 0.001))]
fn greeks_digital_break_option_py(
    py: Python,
    notional: f64,
    expiry: f64,
    break_prob_1y: f64,
    risk_free_rate: f64,
    n_paths: usize,
    bump_size: f64,
) -> PyResult<PyObject> {
    let params = DigitalOptionParams {
        notional,
        expiry,
        break_prob_1y,
        risk_free_rate,
    };
    
    params.validate()
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    
    let (delta, theta, rho, vega) = greeks_digital_break_option(&params, n_paths, bump_size);
    
    let dict = PyDict::new(py);
    dict.set_item("delta", delta)?;
    dict.set_item("theta", theta)?;
    dict.set_item("rho", rho)?;
    dict.set_item("vega", vega)?;
    Ok(dict.into())
}

/// Python wrapper for catastrophe bond greeks - returns dict.
#[pyfunction]
#[pyo3(name = "greeks_cat_bond", signature = (principal, coupon, maturity, break_prob_1y, recovery_rate, risk_free_rate))]
fn greeks_cat_bond_py(
    py: Python,
    principal: f64,
    coupon: f64,
    maturity: f64,
    break_prob_1y: f64,
    recovery_rate: f64,
    risk_free_rate: f64,
) -> PyResult<PyObject> {
    let params = CatBondParams {
        principal,
        coupon,
        maturity,
        break_prob_1y,
        recovery_rate,
        risk_free_rate,
    };
    
    params.validate()
        .map_err(|e| PyErr::new::<pyo3::exceptions::PyValueError, _>(e.to_string()))?;
    
    let (dv01, break_beta, duration, convexity) = greeks_cat_bond(&params);
    
    let dict = PyDict::new(py);
    dict.set_item("dv01", dv01)?;
    dict.set_item("break_beta", break_beta)?;
    dict.set_item("duration", duration)?;
    dict.set_item("convexity", convexity)?;
    Ok(dict.into())
}

/// Python module definition.
#[pymodule]
fn derivative_pricer(_py: Python, m: &PyModule) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(price_digital_break_option_py, m)?)?;
    m.add_function(wrap_pyfunction!(price_cat_bond_py, m)?)?;
    m.add_function(wrap_pyfunction!(price_variance_swap_py, m)?)?;
    m.add_function(wrap_pyfunction!(greeks_digital_break_option_py, m)?)?;
    m.add_function(wrap_pyfunction!(greeks_cat_bond_py, m)?)?;
    
    // Add constants for break prob process
    m.add("CIR", "CIR")?;
    m.add("OU", "OU")?;
    m.add("GBM", "GBM")?;
    
    Ok(())
}