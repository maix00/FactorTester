//! Export marked Nautilus equity at the native portfolio snapshot timestamps.

use std::io::{BufWriter, Write};

use nautilus_backtest::python::engine::PyBacktestEngine;
use nautilus_model::types::Currency;
use pyo3::{exceptions::PyRuntimeError, prelude::*};
use serde_json::json;

use crate::report_file::BudgetedFile;

#[pyfunction]
pub(crate) fn write_backtest_equity(
    engine: &PyBacktestEngine,
    path: &str,
    max_bytes: u64,
    start_ns: u64,
    end_ns: u64,
) -> PyResult<()> {
    (|| -> anyhow::Result<()> {
        let engine = engine.inner();
        anyhow::ensure!(
            engine.backtest_end().is_some(),
            "equity requires a finished backtest"
        );
        anyhow::ensure!(start_ns <= end_ns, "equity start is after end");
        let kernel = engine.kernel();
        let cache = kernel.cache();
        let cache = cache.borrow();
        let portfolio = kernel.portfolio();
        let mut accounts: Vec<_> = cache.account_refs().map(|account| account.id()).collect();
        accounts.sort_unstable();
        let file = BudgetedFile::create(path, max_bytes, "equity report exceeds the byte budget")?;
        let mut out = BufWriter::new(file);
        out.write_all(
            b"{\"schema_version\":1,\"artifact_kind\":\"nautilus_portfolio_equity\",\"series\":[",
        )?;
        let mut written_series = false;
        for account_id in accounts {
            let mut snapshots = portfolio.snapshots(&account_id);
            snapshots.retain(|snapshot| (start_ns..=end_ns).contains(&snapshot.ts_event.as_u64()));
            if snapshots.is_empty() {
                continue;
            }
            snapshots.sort_by_key(|snapshot| snapshot.ts_event);
            // Keep the last observation of a clock tick (for example, shutdown
            // coinciding with the timer). Compare peaks only after deduplication.
            snapshots.reverse();
            snapshots.dedup_by_key(|snapshot| snapshot.ts_event);
            snapshots.reverse();
            let mut currency: Option<Currency> = None;
            let mut peak: Option<f64> = None;
            let mut worst = 0.0_f64;
            let mut timestamps = Vec::with_capacity(snapshots.len());
            let mut values = Vec::with_capacity(snapshots.len());
            let mut drawdown = Vec::with_capacity(snapshots.len());
            let mut max_drawdown = Vec::with_capacity(snapshots.len());
            for snapshot in snapshots {
                timestamps.push(snapshot.ts_event.to_rfc3339());
                let equity = if snapshot.is_stale || !snapshot.unpriced_instruments.is_empty() {
                    None
                } else {
                    snapshot.base_currency_equity.or_else(|| {
                        match snapshot.total_equity.as_slice() {
                            [money] => Some(*money),
                            _ => None,
                        }
                    })
                };
                if let Some(equity) = equity {
                    anyhow::ensure!(
                        currency.is_none_or(|previous| previous == equity.currency),
                        "portfolio equity currency changed for {account_id}",
                    );
                    currency = Some(equity.currency);
                }
                let value = equity.map(|money| money.as_f64());
                let loss = value.and_then(|mark| {
                    let high = peak.map_or(mark, |previous| previous.max(mark));
                    peak = Some(high);
                    (high > 0.0).then(|| (mark - high) / high)
                });
                if let Some(loss) = loss {
                    worst = worst.min(loss);
                }
                values.push(value);
                drawdown.push(loss);
                max_drawdown.push(loss.map(|_| worst));
            }
            if written_series {
                out.write_all(b",")?;
            }
            serde_json::to_writer(
                &mut out,
                &json!({
                    "label": account_id.to_string(),
                    "currency": currency.map(|code| code.to_string()),
                    "timestamps": timestamps,
                    "values": values,
                    "drawdown": drawdown,
                    "max_drawdown": max_drawdown,
                }),
            )?;
            written_series = true;
        }
        out.write_all(b"]}\n")?;
        out.flush()?;
        Ok(())
    })()
    .map_err(|error| PyRuntimeError::new_err(error.to_string()))
}
