pub mod analytical;
pub mod models;
pub mod monte_carlo;

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use pyo3::wrap_pyfunction;

use crate::analytical::{
    greeks_cat_bond, migration_forward, price_cat_bond, scenario_shock,
};
use crate::models::{
    validate_n_paths, BreakProbProcess, CatBondParams, DigitalOptionParams, PricingError,
    VarianceSwapParams,
};
use crate::monte_carlo::{
    greeks_digital_break_option, price_digital_break_option, price_variance_swap,
};

fn to_py_err(e: PricingError) -> PyErr {
    PyErr::new::<PyValueError, _>(e.to_string())
}

/// Python wrapper for digital break option pricing.
#[pyfunction]
#[pyo3(name = "price_digital_break_option", signature = (notional, expiry, break_prob_1y, risk_free_rate, n_paths = 100_000))]
fn price_digital_break_option_py(
    py: Python<'_>,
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
    params.validate().map_err(to_py_err)?;
    validate_n_paths(n_paths).map_err(to_py_err)?;

    py.allow_threads(|| price_digital_break_option(&params, n_paths))
        .map_err(to_py_err)
}

/// Python wrapper for catastrophe bond pricing.
#[pyfunction]
#[pyo3(name = "price_cat_bond", signature = (principal, coupon, maturity, break_prob_1y, recovery_rate, risk_free_rate))]
fn price_cat_bond_py(
    py: Python<'_>,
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
    params.validate().map_err(to_py_err)?;

    py.allow_threads(|| price_cat_bond(&params)).map_err(to_py_err)
}

/// Python wrapper for variance swap pricing.
#[pyfunction]
#[pyo3(name = "price_variance_swap", signature = (strike, notional, maturity, break_prob_process = "CIR", kappa = 2.0, theta = 0.1, sigma = 0.3, n_paths = 50_000, risk_free_rate = 0.05, initial_value = None))]
fn price_variance_swap_py(
    py: Python<'_>,
    strike: f64,
    notional: f64,
    maturity: f64,
    break_prob_process: &str,
    kappa: f64,
    theta: f64,
    sigma: f64,
    n_paths: usize,
    risk_free_rate: f64,
    initial_value: Option<f64>,
) -> PyResult<f64> {
    let process = match break_prob_process.to_uppercase().as_str() {
        "CIR" => BreakProbProcess::CIR,
        "OU" => BreakProbProcess::OU,
        "GBM" => BreakProbProcess::GBM,
        _ => {
            return Err(PyErr::new::<PyValueError, _>(format!(
                "Unknown process: {}",
                break_prob_process
            )))
        }
    };

    let params = VarianceSwapParams {
        strike,
        notional,
        maturity,
        break_prob_process: process,
        kappa,
        theta,
        sigma,
        risk_free_rate,
        initial_value: initial_value.unwrap_or(theta),
    };
    params.validate().map_err(to_py_err)?;
    validate_n_paths(n_paths).map_err(to_py_err)?;

    py.allow_threads(|| price_variance_swap(&params, n_paths))
        .map_err(to_py_err)
}

/// Python wrapper for digital option greeks - returns dict.
#[pyfunction]
#[pyo3(name = "greeks_digital_break_option", signature = (notional, expiry, break_prob_1y, risk_free_rate, n_paths = 20_000, bump_size = 0.001))]
fn greeks_digital_break_option_py(
    py: Python<'_>,
    notional: f64,
    expiry: f64,
    break_prob_1y: f64,
    risk_free_rate: f64,
    n_paths: usize,
    bump_size: f64,
) -> PyResult<Bound<'_, PyDict>> {
    let params = DigitalOptionParams {
        notional,
        expiry,
        break_prob_1y,
        risk_free_rate,
    };
    params.validate().map_err(to_py_err)?;

    let (delta, theta, rho, vega) =
        py.allow_threads(|| greeks_digital_break_option(&params, n_paths, bump_size))
            .map_err(to_py_err)?;

    let dict = PyDict::new(py);
    dict.set_item("delta", delta)?;
    dict.set_item("theta", theta)?;
    dict.set_item("rho", rho)?;
    dict.set_item("vega", vega)?;
    Ok(dict)
}

/// Python wrapper for catastrophe bond greeks - returns dict.
#[pyfunction]
#[pyo3(name = "greeks_cat_bond", signature = (principal, coupon, maturity, break_prob_1y, recovery_rate, risk_free_rate))]
fn greeks_cat_bond_py(
    py: Python<'_>,
    principal: f64,
    coupon: f64,
    maturity: f64,
    break_prob_1y: f64,
    recovery_rate: f64,
    risk_free_rate: f64,
) -> PyResult<Bound<'_, PyDict>> {
    let params = CatBondParams {
        principal,
        coupon,
        maturity,
        break_prob_1y,
        recovery_rate,
        risk_free_rate,
    };
    params.validate().map_err(to_py_err)?;

    let (dv01, break_beta, duration, convexity) =
        py.allow_threads(|| greeks_cat_bond(&params)).map_err(to_py_err)?;

    let dict = PyDict::new(py);
    dict.set_item("dv01", dv01)?;
    dict.set_item("break_beta", break_beta)?;
    dict.set_item("duration", duration)?;
    dict.set_item("convexity", convexity)?;
    Ok(dict)
}

/// Python wrapper for migration_forward.
#[pyfunction]
#[pyo3(name = "migration_forward", signature = (spot_ratio, r_pqc, r_btc, t))]
fn migration_forward_py(
    py: Python<'_>,
    spot_ratio: f64,
    r_pqc: f64,
    r_btc: f64,
    t: f64,
) -> PyResult<f64> {
    py.allow_threads(|| migration_forward(spot_ratio, r_pqc, r_btc, t))
        .map_err(to_py_err)
}

/// Python wrapper for scenario_shock.
#[pyfunction]
#[pyo3(name = "scenario_shock", signature = (principal, coupon, maturity, break_prob_1y, recovery_rate, risk_free_rate, break_prob_shock = 0.0, rate_shock = 0.0))]
fn scenario_shock_py(
    py: Python<'_>,
    principal: f64,
    coupon: f64,
    maturity: f64,
    break_prob_1y: f64,
    recovery_rate: f64,
    risk_free_rate: f64,
    break_prob_shock: f64,
    rate_shock: f64,
) -> PyResult<Bound<'_, PyDict>> {
    let params = CatBondParams {
        principal,
        coupon,
        maturity,
        break_prob_1y,
        recovery_rate,
        risk_free_rate,
    };
    let (base_price, shocked_price, pnl) =
        py.allow_threads(|| scenario_shock(&params, break_prob_shock, rate_shock))
            .map_err(to_py_err)?;

    let dict = PyDict::new(py);
    dict.set_item("base_price", base_price)?;
    dict.set_item("shocked_price", shocked_price)?;
    dict.set_item("pnl", pnl)?;
    Ok(dict)
}

/// Python module definition.
#[pymodule]
fn _native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(price_digital_break_option_py, m)?)?;
    m.add_function(wrap_pyfunction!(price_cat_bond_py, m)?)?;
    m.add_function(wrap_pyfunction!(price_variance_swap_py, m)?)?;
    m.add_function(wrap_pyfunction!(greeks_digital_break_option_py, m)?)?;
    m.add_function(wrap_pyfunction!(greeks_cat_bond_py, m)?)?;
    m.add_function(wrap_pyfunction!(migration_forward_py, m)?)?;
    m.add_function(wrap_pyfunction!(scenario_shock_py, m)?)?;

    // Add constants for break prob process
    m.add("CIR", "CIR")?;
    m.add("OU", "OU")?;
    m.add("GBM", "GBM")?;

    Ok(())
}
