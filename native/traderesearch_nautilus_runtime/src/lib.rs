//! Composition only: one Nautilus binary/registry with independent factor bridge.
#![cfg_attr(target_vendor = "apple", allow(linker_messages))]
use std::time::Duration;

#[cfg(feature = "mimalloc")]
use mimalloc::MiMalloc;
use nautilus_backtest::python::engine::PyBacktestEngine;
use nautilus_common::live::runtime::shutdown_runtime;
use nautilus_core::Params;
use nautilus_factor_bridge::{
    family::{ConsumerSpec, ExecutionRouteConfig},
    plan::PrecomputedFactorSeries,
    runtime::{
        install_factor_precompute_runtime, install_family_runtime, FactorPrecomputeRuntimeHandle,
        FamilyRuntimeHandle,
    },
};
use nautilus_model::data::BarType;
use nautilus_system::python::controller::PyController;
use pyo3::{exceptions::PyRuntimeError, prelude::*, types::PyModule};
mod account_report;
mod equity_report;
mod historical_fee;
mod report_file;
mod position_report;
mod turnover_report;
mod resting_orders;
mod shared_input;

#[cfg(feature = "mimalloc")]
#[global_allocator]
static GLOBAL: MiMalloc = MiMalloc;

const NAUTILUS_MODULE: &str = "nautilus_trader._libnautilus";
const RUNTIME_SHUTDOWN_TIMEOUT_SECS: u64 = 10;

#[pyfunction]
fn _shutdown_nautilus_runtime() {
    shutdown_runtime(Duration::from_secs(RUNTIME_SHUTDOWN_TIMEOUT_SECS));
}

fn register_submodule(
    module: &Bound<'_, PyModule>,
    sys_modules: &Bound<'_, PyAny>,
    name: &str,
) -> PyResult<()> {
    sys_modules.set_item(format!("{NAUTILUS_MODULE}.{name}"), module.getattr(name)?)?;
    Ok(())
}

fn parse_bar_input_streams(json: &str) -> PyResult<(usize, Vec<usize>)> {
    if json == "null" || json.is_empty() {
        return Ok((1, Vec::new()));
    }
    let value: serde_json::Value =
        serde_json::from_str(json).map_err(|error| PyRuntimeError::new_err(error.to_string()))?;
    let stream_count = value
        .get("stream_count")
        .and_then(serde_json::Value::as_u64)
        .and_then(|number| usize::try_from(number).ok())
        .ok_or_else(|| {
            PyRuntimeError::new_err("bar input stream_count must be a positive integer")
        })?;
    if stream_count == 0 {
        return Err(PyRuntimeError::new_err(
            "bar input stream_count must be positive",
        ));
    }
    let field_streams = value
        .get("field_streams")
        .and_then(serde_json::Value::as_array)
        .ok_or_else(|| PyRuntimeError::new_err("bar input field_streams must be an array"))?
        .iter()
        .map(|entry| {
            entry
                .as_u64()
                .and_then(|number| usize::try_from(number).ok())
                .ok_or_else(|| {
                    PyRuntimeError::new_err(
                        "bar input stream indices must be non-negative integers",
                    )
                })
        })
        .collect::<PyResult<Vec<_>>>()?;
    // `stream_count` is the reserved per-product sentinel for a typed source
    // column that is absent from that product's receipt-bound Bundle.
    if field_streams.iter().any(|index| *index > stream_count) {
        return Err(PyRuntimeError::new_err(
            "bar input stream index is outside stream_count and its missing sentinel",
        ));
    }
    Ok((stream_count, field_streams))
}

#[pyclass(unsendable)]
struct FactorRuntimeHandle {
    inner: FamilyRuntimeHandle,
}

#[pymethods]
impl FactorRuntimeHandle {
    fn latest_output(&self, output: usize) -> PyResult<(i64, i64, Vec<f64>)> {
        self.inner
            .latest_output(output)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    fn raise_if_failed(&self) -> PyResult<()> {
        self.inner
            .raise_if_failed()
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }
    fn ensure_success(&self) -> PyResult<()> {
        self.inner
            .ensure_success()
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }
    #[getter]
    fn slice_count(&self) -> usize {
        self.inner.slice_count()
    }
    #[getter]
    fn rank_passes(&self) -> usize {
        self.inner.rank_passes()
    }
    #[getter]
    fn consumer_strategy_ids(&self) -> Vec<(String, String)> {
        self.inner.consumer_strategy_ids.clone()
    }
    #[getter]
    fn node_count(&self) -> usize {
        self.inner.node_count
    }
    #[getter]
    fn consumer_counts(&self) -> Vec<usize> {
        self.inner.consumer_counts()
    }

    fn precomputed_remaining(&self) -> PyResult<usize> {
        self.inner
            .precomputed_remaining()
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    fn precomputed_bytes(&self) -> PyResult<usize> {
        self.inner
            .precomputed_bytes()
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }
}

#[pyclass(unsendable)]
struct FactorPrecomputeHandle {
    inner: FactorPrecomputeRuntimeHandle,
}

#[pymethods]
impl FactorPrecomputeHandle {
    fn ensure_success(&self) -> PyResult<()> {
        self.inner
            .ensure_success()
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))
    }

    #[getter]
    fn rows(&self) -> usize {
        self.inner.rows()
    }

    fn take_precomputed_series(&self) -> PyResult<PrecomputedFactorSeriesHandle> {
        let inner = self
            .inner
            .take_series()
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
        Ok(PrecomputedFactorSeriesHandle { inner: Some(inner) })
    }
}

#[pyclass(unsendable)]
struct PrecomputedFactorSeriesHandle {
    inner: Option<PrecomputedFactorSeries>,
}

#[pymethods]
impl PrecomputedFactorSeriesHandle {
    #[getter]
    fn rows(&self) -> usize {
        self.inner.as_ref().map_or(0, PrecomputedFactorSeries::rows)
    }

    #[getter]
    fn bytes(&self) -> usize {
        self.inner
            .as_ref()
            .map_or(0, PrecomputedFactorSeries::bytes)
    }
}

#[pyfunction]
#[pyo3(signature=(engine,plan_json,products,bar_types,consumers_json,calendar_json="[]",trace_path=None,execution_routes_json="[]",precomputed=None,bar_subscription_params_json="[]",bar_input_streams_json="null",trace_max_bytes=None))]
fn attach_factor_family(
    mut engine: PyRefMut<'_, PyBacktestEngine>,
    plan_json: &str,
    products: Vec<String>,
    bar_types: Vec<String>,
    consumers_json: &str,
    calendar_json: &str,
    trace_path: Option<&str>,
    execution_routes_json: &str,
    mut precomputed: Option<PyRefMut<'_, PrecomputedFactorSeriesHandle>>,
    bar_subscription_params_json: &str,
    bar_input_streams_json: &str,
    trace_max_bytes: Option<u64>,
) -> PyResult<FactorRuntimeHandle> {
    let types = bar_types
        .iter()
        .map(|value| value.parse::<BarType>())
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let consumers: Vec<ConsumerSpec> =
        serde_json::from_str(consumers_json).map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let calendar =
        serde_json::from_str(calendar_json).map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let execution_routes: Vec<ExecutionRouteConfig> =
        serde_json::from_str(execution_routes_json)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let bar_subscription_params: Vec<Params> =
        serde_json::from_str(bar_subscription_params_json)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let (stream_count, field_streams) = parse_bar_input_streams(bar_input_streams_json)?;
    let precomputed = precomputed
        .as_mut()
        .map(|handle| {
            handle.inner.take().ok_or_else(|| {
                PyRuntimeError::new_err("precomputed factor series was already consumed")
            })
        })
        .transpose()?;
    let inner = install_family_runtime(
        engine.inner_mut(),
        plan_json,
        &products,
        &types,
        stream_count,
        field_streams,
        bar_subscription_params,
        consumers,
        execution_routes,
        calendar,
        trace_path,
        trace_max_bytes,
        precomputed,
    )
    .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    Ok(FactorRuntimeHandle { inner })
}

#[pyfunction]
#[pyo3(signature=(engine,plan_json,products,bar_types,max_rows,max_bytes=268435456,calendar_json="[]",bar_subscription_params_json="[]",bar_input_streams_json="null"))]
fn attach_factor_precompute(
    mut engine: PyRefMut<'_, PyBacktestEngine>,
    plan_json: &str,
    products: Vec<String>,
    bar_types: Vec<String>,
    max_rows: usize,
    max_bytes: usize,
    calendar_json: &str,
    bar_subscription_params_json: &str,
    bar_input_streams_json: &str,
) -> PyResult<FactorPrecomputeHandle> {
    let types = bar_types
        .iter()
        .map(|value| value.parse::<BarType>())
        .collect::<Result<Vec<_>, _>>()
        .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let calendar =
        serde_json::from_str(calendar_json).map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let bar_subscription_params: Vec<Params> =
        serde_json::from_str(bar_subscription_params_json)
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    let (stream_count, field_streams) = parse_bar_input_streams(bar_input_streams_json)?;
    let inner = install_factor_precompute_runtime(
        engine.inner_mut(),
        plan_json,
        &products,
        &types,
        stream_count,
        field_streams,
        bar_subscription_params,
        calendar,
        max_rows,
        max_bytes,
    )
    .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
    Ok(FactorPrecomputeHandle { inner })
}

#[pymodule]
fn _libnautilus(py: Python<'_>, module: &Bound<'_, PyModule>) -> PyResult<()> {
    #[cfg(feature = "mimalloc")]
    nautilus_common::logging::headers::register_allocator_mimalloc();

    let sys = PyModule::import(py, "sys")?;
    let modules = sys.getattr("modules")?;
    let sys_modules: &Bound<'_, PyAny> = modules.cast()?;
    sys_modules.set_item(NAUTILUS_MODULE, module)?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_analysis::python::analysis))?;
    register_submodule(module, sys_modules, "analysis")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_core::python::core))?;
    register_submodule(module, sys_modules, "core")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_common::python::common))?;
    register_submodule(module, sys_modules, "common")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_data::python::data))?;
    register_submodule(module, sys_modules, "data")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_execution::python::execution))?;
    register_submodule(module, sys_modules, "execution")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_live::python::live))?;
    register_submodule(module, sys_modules, "live")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_model::python::model))?;
    register_submodule(module, sys_modules, "model")?;

    module.add_wrapped(pyo3::wrap_pymodule!(
        nautilus_persistence::python::persistence
    ))?;
    register_submodule(module, sys_modules, "persistence")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_portfolio::python::portfolio))?;
    register_submodule(module, sys_modules, "portfolio")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_risk::python::risk))?;
    register_submodule(module, sys_modules, "risk")?;

    module.add_wrapped(pyo3::wrap_pymodule!(
        nautilus_serialization::python::serialization
    ))?;
    register_submodule(module, sys_modules, "serialization")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_trading::python::trading))?;
    module
        .getattr("trading")?
        .cast::<PyModule>()?
        .add_class::<PyController>()?;
    register_submodule(module, sys_modules, "trading")?;

    module.add_wrapped(pyo3::wrap_pymodule!(nautilus_backtest::python::backtest))?;
    register_submodule(module, sys_modules, "backtest")?;

    // This composition includes the factor kernel's observed-bar source
    // ordinal contract. Python checks it before submitting an anchored plan.
    module.add("FACTOR_OBSERVED_SOURCE_ORDINAL_VERSION", 1u8)?;
    module.add_function(wrap_pyfunction!(attach_factor_family, module)?)?;
    module.add_function(wrap_pyfunction!(attach_factor_precompute, module)?)?;
    module.add_function(wrap_pyfunction!(
        shared_input::replay_shared_inputs,
        module
    )?)?;
    module.add_class::<FactorRuntimeHandle>()?;
    module.add_class::<FactorPrecomputeHandle>()?;
    module.add_class::<PrecomputedFactorSeriesHandle>()?;

    module.add_class::<account_report::AccountReport>()?;
    module.add_function(wrap_pyfunction!(account_report::account_report, module)?)?;
    module.add_function(wrap_pyfunction!(historical_fee::install_historical_fee_model, module)?)?;
    module.add_class::<position_report::PositionReport>()?;
    module.add_function(wrap_pyfunction!(position_report::position_report, module)?)?;
    module.add_function(wrap_pyfunction!(turnover_report::backtest_turnover_report, module)?)?;
    module.add_function(wrap_pyfunction!(equity_report::write_backtest_equity, module)?)?;
    module.add_function(wrap_pyfunction!(resting_orders::write_backtest_resting_prices, module)?)?;
    module.add_function(wrap_pyfunction!(_shutdown_nautilus_runtime, module)?)?;
    let shutdown_callable = module.getattr("_shutdown_nautilus_runtime")?;
    let atexit = PyModule::import(py, "atexit")?;
    atexit.call_method1("register", (shutdown_callable,))?;
    Ok(())
}
