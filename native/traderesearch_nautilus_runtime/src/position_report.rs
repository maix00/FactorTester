//! Bounded reading of current and archived Nautilus position rows.

use std::{cell::RefCell, collections::HashSet, rc::Rc, vec::IntoIter};

use nautilus_backtest::python::engine::PyBacktestEngine;
use nautilus_common::cache::Cache;
use nautilus_core::UnixNanos;
use nautilus_model::{identifiers::PositionId, position::Position};
use pyo3::{exceptions::PyRuntimeError, prelude::*};

struct PositionRow {
    id: PositionId,
    opened: UnixNanos,
    closed: Option<UnixNanos>,
    archive_location: Option<(PositionId, usize)>,
    has_snapshots: bool,
}

#[pyclass(unsendable)]
pub(crate) struct PositionReport {
    cache: Rc<RefCell<Cache>>,
    rows: IntoIter<PositionRow>,
}

#[pymethods]
impl PositionReport {
    fn next_batch(&mut self) -> PyResult<(Vec<Position>, Vec<PositionId>)> {
        const BATCH_ROWS: usize = 512;
        let cache = self.cache.borrow();
        let mut positions = Vec::with_capacity(BATCH_ROWS.min(self.rows.len()));
        let mut snapshot_ids = Vec::new();
        for row in self.rows.by_ref().take(BATCH_ROWS) {
            let position = match row.archive_location {
                Some((id, index)) => cache.position_snapshot_ref(&id, index).cloned(),
                None => cache
                    .position_ref(&row.id)
                    .map(|position| (*position).clone()),
            }
            .ok_or_else(|| PyRuntimeError::new_err("Nautilus position report cache changed"))?;
            if row.has_snapshots {
                snapshot_ids.push(row.id);
            }
            positions.push(position);
        }
        Ok((positions, snapshot_ids))
    }
}

#[pyfunction]
pub(crate) fn position_report(engine: &PyBacktestEngine) -> PositionReport {
    let cache = engine.inner().kernel().cache.clone();
    let rows = {
        let cache = cache.borrow();
        let positions = cache.positions_refs(None, None, None, None, None);
        let mut rows = Vec::with_capacity(positions.len() + cache.position_snapshots_total_count());
        let mut archived_ids = HashSet::new();
        rows.extend(cache.position_snapshot_refs().map(|(id, index, position)| {
            archived_ids.insert(position.id);
            PositionRow {
                id: position.id,
                opened: position.ts_opened,
                closed: position.ts_closed,
                archive_location: Some((id, index)),
                has_snapshots: true,
            }
        }));
        rows.extend(positions.into_iter().map(|position| PositionRow {
            id: position.id,
            opened: position.ts_opened,
            closed: position.ts_closed,
            archive_location: None,
            has_snapshots: archived_ids.contains(&position.id),
        }));

        // Use the archived row's report ID for sorting. The originating
        // position ID is only the key into the cache's snapshot bucket.
        rows.sort_unstable_by_key(|row| {
            (
                row.opened,
                row.closed.is_none(),
                row.closed,
                row.id,
                row.archive_location,
            )
        });
        rows.into_iter()
    };
    PositionReport { cache, rows }
}
