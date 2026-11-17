//! Project resting prices from copies of Nautilus orders through their native event model.

use std::{
    fs::{File, OpenOptions},
    io::{self, BufWriter, Write},
};

use flate2::{Compression, write::GzEncoder};
use nautilus_backtest::python::engine::PyBacktestEngine;
use nautilus_model::{
    enums::OrderType,
    events::OrderEventAny,
    orders::{Order, OrderAny},
    types::{Price, Quantity},
};
use pyo3::{exceptions::PyRuntimeError, prelude::*};

struct BudgetedFile {
    file: File,
    remaining: u64,
}

impl Write for BudgetedFile {
    fn write(&mut self, bytes: &[u8]) -> io::Result<usize> {
        if bytes.len() as u64 > self.remaining {
            return Err(io::Error::other(
                "resting order prices exceed the compressed byte budget",
            ));
        }
        let written = self.file.write(bytes)?;
        self.remaining -= written as u64;
        Ok(written)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.file.flush()
    }
}

fn resting_price(order: &OrderAny, acknowledged: bool) -> Option<(Price, Quantity)> {
    let leaves = order.leaves_qty();
    if !acknowledged || !order.is_open() || leaves.is_zero() {
        return None;
    }
    let priced = match order.order_type() {
        OrderType::Limit | OrderType::MarketToLimit => true,
        OrderType::StopLimit | OrderType::LimitIfTouched | OrderType::TrailingStopLimit => {
            order.is_triggered() == Some(true)
        }
        _ => false,
    };
    if priced {
        order.price().map(|price| (price, leaves))
    } else {
        None
    }
}

fn project_order(
    source: &OrderAny,
    end_ns: u64,
    mut write: impl FnMut(u64, u64, Price, Quantity) -> anyhow::Result<()>,
) -> anyhow::Result<()> {
    if !matches!(
        source.order_type(),
        OrderType::Limit
            | OrderType::MarketToLimit
            | OrderType::StopLimit
            | OrderType::LimitIfTouched
            | OrderType::TrailingStopLimit
    ) {
        return Ok(());
    }
    let Ok(mut projection) = OrderAny::try_from(source.init_event().clone()) else {
        anyhow::bail!("Nautilus rejected a cached order's initialization");
    };
    let mut observed = source.init_event().ts_event.as_u64();
    let mut acknowledged = false;
    let mut active: Option<(u64, Price, Quantity)> = None;
    for event in source.events().into_iter().skip(1) {
        observed = observed.max(event.ts_event().as_u64());
        acknowledged |= matches!(
            event,
            OrderEventAny::Accepted(_) | OrderEventAny::Triggered(_) | OrderEventAny::Filled(_)
        );
        projection.apply(event.clone())?;
        let next = resting_price(&projection, acknowledged);
        if next == active.map(|(_, price, leaves)| (price, leaves)) {
            continue;
        }
        if let Some((start, price, leaves)) = active.take() {
            let end = observed.min(end_ns);
            if end > start {
                write(start, end, price, leaves)?;
            }
        }
        active = next.map(|(price, leaves)| (observed, price, leaves));
    }
    if let Some((start, price, leaves)) = active
        && end_ns > start
    {
        write(start, end_ns, price, leaves)?;
    }
    Ok(())
}

#[pyfunction]
pub(crate) fn write_backtest_resting_prices(
    engine: &PyBacktestEngine,
    path: &str,
    max_bytes: u64,
) -> PyResult<()> {
    (|| -> anyhow::Result<()> {
        let end_ns = engine
            .inner()
            .backtest_end()
            .ok_or_else(|| anyhow::anyhow!("resting prices require a finished backtest"))?
            .as_u64();
        let file = OpenOptions::new().write(true).create_new(true).open(path)?;
        let compressed = GzEncoder::new(
            BudgetedFile {
                file,
                remaining: max_bytes,
            },
            Compression::fast(),
        );
        let mut writer = csv::Writer::from_writer(BufWriter::with_capacity(65_536, compressed));
        writer.write_record([
            "client_order_id",
            "instrument_id",
            "strategy_id",
            "side",
            "start_ns",
            "end_ns",
            "price",
            "leaves_qty",
        ])?;
        let handle = engine.inner().kernel().cache();
        let cache = handle.borrow();
        let ids = cache.client_order_ids_view(None, None, None, None);
        let mut sorted: Vec<_> = ids.iter().collect();
        sorted.sort_unstable();
        for id in sorted {
            let order = cache
                .order(id)
                .ok_or_else(|| anyhow::anyhow!("cached order disappeared"))?;
            project_order(&order, end_ns, |start, end, price, leaves| {
                writer.serialize((
                    id.to_string(),
                    order.instrument_id().to_string(),
                    order.strategy_id().to_string(),
                    order.order_side().to_string(),
                    start,
                    end,
                    price.to_string(),
                    leaves.to_string(),
                ))?;
                Ok(())
            })?;
        }
        let buffer = writer
            .into_inner()
            .map_err(|err| io::Error::other(err.to_string()))?;
        let mut encoder = buffer
            .into_inner()
            .map_err(io::IntoInnerError::into_error)?;
        encoder.try_finish()?;
        Ok(())
    })()
    .map_err(|error| PyRuntimeError::new_err(error.to_string()))
}
