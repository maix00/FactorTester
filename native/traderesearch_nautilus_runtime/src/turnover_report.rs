//! Summarize executed notional against native opening equity by account and UTC day.

use std::collections::{BTreeMap, HashMap, HashSet};

use nautilus_backtest::python::engine::PyBacktestEngine;
use nautilus_core::UnixNanos;
use nautilus_model::{
    events::OrderEventAny,
    identifiers::AccountId,
    instruments::Instrument,
    orders::Order,
    types::{Currency, Money, fixed::FIXED_PRECISION},
};
use pyo3::{exceptions::PyRuntimeError, prelude::*};
use serde_json::json;

const DAY_NS: u64 = 86_400_000_000_000;

struct TurnoverDay {
    first_fill_ns: u64,
    fills: usize,
    unpriced_fills: usize,
    notional: HashMap<Currency, i128>,
    opening_equity: Option<Money>,
}

#[pyfunction]
pub(crate) fn backtest_turnover_report(engine: &PyBacktestEngine) -> PyResult<String> {
    let engine = engine.inner();
    let kernel = engine.kernel();
    let cache_handle = kernel.cache();
    let cache = cache_handle.borrow();
    let mut days = BTreeMap::<(AccountId, u64), TurnoverDay>::new();
    let mut corrected = HashSet::new();

    for order_id in cache.client_order_ids_view(None, None, None, None).iter() {
        let order = cache
            .order(order_id)
            .ok_or_else(|| PyRuntimeError::new_err("Nautilus turnover order disappeared"))?;
        for event in order.events() {
            let fill = match event {
                OrderEventAny::Filled(fill) => fill,
                OrderEventAny::FillVoided(event) => {
                    corrected.insert(event.account_id);
                    continue;
                }
                _ => continue,
            };
            let ts = fill.ts_event.as_u64();
            let day = days
                .entry((fill.account_id, ts / DAY_NS))
                .or_insert_with(|| TurnoverDay {
                    first_fill_ns: ts,
                    fills: 0,
                    unpriced_fills: 0,
                    notional: HashMap::new(),
                    opening_equity: None,
                });
            day.first_fill_ns = day.first_fill_ns.min(ts);
            day.fills += 1;
            let notional = cache
                .instrument(&fill.instrument_id)
                .and_then(|instrument| {
                    instrument
                        .try_calculate_notional_value(fill.last_qty, fill.last_px, None)
                        .ok()
                });
            if let Some(notional) = notional {
                let total = day.notional.entry(notional.currency).or_default();
                *total = total
                    .checked_add(i128::from(notional.raw()).abs())
                    .ok_or_else(|| {
                        PyRuntimeError::new_err("Nautilus daily notional exceeds range")
                    })?;
            } else {
                day.unpriced_fills += 1;
            }
        }
    }

    let start_day = engine.backtest_start().map(|start| start.as_u64() / DAY_NS);
    let portfolio = kernel.portfolio();
    for account in cache.account_refs() {
        for snapshot in portfolio.snapshots(&account.id()) {
            let ts = snapshot.ts_event.as_u64();
            let day_index = ts / DAY_NS;
            let Some(day) = days.get_mut(&(account.id(), day_index)) else {
                continue;
            };
            if day.opening_equity.is_some()
                || ts > day.first_fill_ns
                || (!ts.is_multiple_of(DAY_NS) && Some(day_index) != start_day)
                || snapshot.is_stale
                || !snapshot.unpriced_instruments.is_empty()
            {
                continue;
            }
            day.opening_equity =
                snapshot
                    .base_currency_equity
                    .or_else(|| match snapshot.total_equity.as_slice() {
                        [equity] => Some(*equity),
                        _ => None,
                    });
        }
    }

    let mut averages = BTreeMap::<AccountId, (usize, usize, f64)>::new();
    let rows: Vec<_> = days
        .into_iter()
        .map(|((account, day_index), day)| {
            let equity = day.opening_equity;
            let amount = equity
                .and_then(|value| day.notional.get(&value.currency))
                .copied();
            let reason = if corrected.contains(&account) {
                Some("fill_correction")
            } else if day.unpriced_fills > 0 {
                Some("unpriced_fills")
            } else if equity.is_none_or(|value| value.raw() <= 0) {
                Some("opening_equity_unavailable")
            } else if day.notional.len() != 1 || amount.is_none() {
                Some("currency_mismatch")
            } else {
                None
            };
            let ratio = if reason.is_none() {
                amount
                    .zip(equity)
                    .map(|(raw, value)| raw as f64 / value.raw() as f64)
            } else {
                None
            };
            let (fill_days, observations, total) = averages.entry(account).or_default();
            *fill_days += 1;
            if let Some(value) = ratio {
                *observations += 1;
                *total += value;
            }
            let utc_date = UnixNanos::from(day_index * DAY_NS).to_rfc3339();
            json!({
                "account_id": account.to_string(),
                "utc_date": &utc_date[..10],
                "fills": day.fills,
                "currency": equity.map(|value| value.currency.to_string()),
                "opening_equity": equity.map(|value| value.as_decimal().to_string()),
                "executed_notional": ratio.and(amount).map(|raw| {
                    let scale = 10_i128.pow(u32::from(FIXED_PRECISION));
                    let (whole, fraction) = (raw / scale, raw % scale);
                    format!("{whole}.{fraction:0width$}", width = usize::from(FIXED_PRECISION))
                }),
                "turnover": ratio,
                "unavailable_reason": reason,
            })
        })
        .collect();
    let accounts: Vec<_> = averages
        .into_iter()
        .map(|(account, (fill_days, observations, total))| {
            json!({
                "account_id": account.to_string(),
                "fill_days": fill_days,
                "observations": observations,
                "average": (observations > 0).then(|| total / observations as f64),
            })
        })
        .collect();
    serde_json::to_string(&json!({"rows": rows, "accounts": accounts}))
        .map_err(|error| PyRuntimeError::new_err(error.to_string()))
}
