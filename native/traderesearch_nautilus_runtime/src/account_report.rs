//! Read bounded account-event batches from a completed Nautilus replay.

use std::{cell::RefCell, rc::Rc, vec::IntoIter};

use nautilus_backtest::python::engine::PyBacktestEngine;
use nautilus_common::cache::Cache;
use nautilus_model::{
    accounts::AccountAny,
    events::AccountState,
    identifiers::{AccountId, Venue},
};
use pyo3::{exceptions::PyRuntimeError, prelude::*};

fn account_events(account: &AccountAny) -> &[AccountState] {
    match account {
        AccountAny::Margin(account) => &account.base.events,
        AccountAny::Cash(account) => &account.base.events,
        AccountAny::Betting(account) => &account.base.events,
        AccountAny::Wallet(account) => &account.base.events,
    }
}

#[pyclass(unsendable)]
pub(crate) struct AccountReport {
    cache: Rc<RefCell<Cache>>,
    account_id: Option<AccountId>,
    indices: IntoIter<usize>,
}

#[pymethods]
impl AccountReport {
    fn next_batch(&mut self) -> PyResult<Vec<AccountState>> {
        const BATCH_ROWS: usize = 2048;
        let Some(account_id) = self.account_id.filter(|_| self.indices.len() > 0) else {
            return Ok(Vec::new());
        };
        let cache = self.cache.borrow();
        let account = cache
            .account(&account_id)
            .ok_or_else(|| PyRuntimeError::new_err("Nautilus report account disappeared"))?;
        let events = account_events(&account);
        self.indices
            .by_ref()
            .take(BATCH_ROWS)
            .map(|index| {
                events.get(index).cloned().ok_or_else(|| {
                    PyRuntimeError::new_err("Nautilus report account history changed")
                })
            })
            .collect()
    }
}

#[pyfunction]
pub(crate) fn account_report(engine: &PyBacktestEngine, venue: Venue) -> AccountReport {
    let cache = engine.inner().kernel().cache.clone();
    let (account_id, indices) = {
        let cache = cache.borrow();
        if let Some(account) = cache.account_for_venue(&venue) {
            let events = account_events(&account);
            let mut indices: Vec<usize> = (0..events.len()).collect();
            indices.sort_unstable_by_key(|&index| (events[index].ts_event, index));
            (Some(account.id()), indices.into_iter())
        } else {
            (None, Vec::new().into_iter())
        }
    };
    AccountReport {
        cache,
        account_id,
        indices,
    }
}
