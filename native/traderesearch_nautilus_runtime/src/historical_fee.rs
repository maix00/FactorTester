//! Point-in-time commission on Nautilus's own fill clock and inventory allocation.

use std::{cell::RefCell, collections::HashMap, rc::Rc, str::FromStr};

use anyhow::{Context, ensure};
use nautilus_backtest::python::engine::PyBacktestEngine;
use nautilus_common::clock::Clock;
use nautilus_execution::models::fee::{FeeModel, FeeModelHandle};
use nautilus_model::{
    identifiers::{InstrumentId, Venue},
    instruments::{Instrument, InstrumentAny},
    orders::OrderAny,
    position::PositionFillAllocation,
    types::{Money, Price, Quantity},
};
use pyo3::{exceptions::PyValueError, prelude::*};
use rust_decimal::Decimal;

type FeeRuleInput = (u64, String, [(String, String); 3]);

struct Rate {
    by_money: Decimal,
    by_volume: Decimal,
}

struct FeeRule {
    effective_ns: u64,
    multiplier: Decimal,
    // Opening, closing carried inventory, closing today's inventory.
    rates: [Rate; 3],
}

impl TryFrom<FeeRuleInput> for FeeRule {
    type Error = anyhow::Error;

    fn try_from(
        (effective_ns, multiplier, [open, close, close_today]): FeeRuleInput,
    ) -> anyhow::Result<Self> {
        let multiplier = Decimal::from_str(&multiplier)?;
        ensure!(
            multiplier > Decimal::ZERO,
            "contract multiplier must be positive"
        );
        let parse = |(money, volume): (String, String)| -> anyhow::Result<Rate> {
            let by_money = Decimal::from_str(&money)?;
            let by_volume = Decimal::from_str(&volume)?;
            ensure!(
                by_money >= Decimal::ZERO && by_volume >= Decimal::ZERO,
                "fee rates must be nonnegative"
            );
            Ok(Rate {
                by_money,
                by_volume,
            })
        };
        Ok(Self {
            effective_ns,
            multiplier,
            rates: [parse(open)?, parse(close)?, parse(close_today)?],
        })
    }
}

struct HistoricalFeeModel {
    clock: Rc<RefCell<dyn Clock>>,
    schedules: HashMap<InstrumentId, Vec<FeeRule>>,
}

impl FeeModel for HistoricalFeeModel {
    fn get_commission(
        &self,
        _order: &OrderAny,
        _quantity: Quantity,
        _price: Price,
        _instrument: &InstrumentAny,
    ) -> anyhow::Result<Money> {
        anyhow::bail!("historical commissions require an inventory allocation")
    }

    fn get_commission_with_position_context(
        &self,
        _order: &OrderAny,
        _quantity: Quantity,
        price: Price,
        instrument: &InstrumentAny,
        _underlying_price: Option<Price>,
        allocation: PositionFillAllocation,
    ) -> anyhow::Result<Money> {
        let id = instrument.id();
        let schedule = self
            .schedules
            .get(&id)
            .with_context(|| format!("missing fee schedule for {id}"))?;
        let now = u64::from(self.clock.borrow().timestamp_ns());
        let boundary = schedule.partition_point(|rule| rule.effective_ns <= now);
        ensure!(
            boundary != 0,
            "no fee rule for {id} effective at fill {now}"
        );
        let rule = &schedule[boundary - 1];
        ensure!(
            rule.multiplier == instrument.multiplier().as_decimal(),
            "fee multiplier disagrees with {id}"
        );
        let price = price.as_decimal();
        let quantities = [
            allocation.open_qty,
            allocation.close_yesterday_qty,
            allocation.close_today_qty,
        ];
        let amount = quantities
            .into_iter()
            .zip(&rule.rates)
            .try_fold(Decimal::ZERO, |total, (quantity, rate)| {
                let quantity = quantity.as_decimal();
                price
                    .checked_mul(quantity)?
                    .checked_mul(rule.multiplier)?
                    .checked_mul(rate.by_money)?
                    .checked_add(quantity.checked_mul(rate.by_volume)?)?
                    .checked_add(total)
            })
            .context("fee amount exceeds decimal range")?;
        Ok(Money::from_decimal(amount, instrument.quote_currency())?)
    }
}

#[pyfunction]
pub(crate) fn install_historical_fee_model(
    mut engine: PyRefMut<'_, PyBacktestEngine>,
    venue: Venue,
    schedules: HashMap<String, Vec<FeeRuleInput>>,
) -> PyResult<()> {
    let result = (|| -> anyhow::Result<()> {
        ensure!(!schedules.is_empty(), "historical fee schedules are empty");
        let mut parsed = HashMap::with_capacity(schedules.len());
        for (instrument, rows) in schedules {
            let id = InstrumentId::from_str(&instrument)?;
            ensure!(
                id.venue == venue,
                "fee schedule for {id} is outside {venue}"
            );
            let rules = rows
                .into_iter()
                .map(FeeRule::try_from)
                .collect::<anyhow::Result<Vec<_>>>()?;
            ensure!(!rules.is_empty(), "fee schedule for {id} is empty");
            ensure!(
                rules
                    .windows(2)
                    .all(|pair| pair[0].effective_ns < pair[1].effective_ns),
                "fee schedule for {id} must be strictly ordered"
            );
            ensure!(
                rules
                    .iter()
                    .all(|rule| rule.multiplier == rules[0].multiplier),
                "fee multiplier changes within {id}"
            );
            ensure!(
                parsed.insert(id, rules).is_none(),
                "duplicate fee schedule for {id}"
            );
        }
        let clock = engine.inner().kernel().clock();
        engine.inner_mut().set_venue_fee_model(
            venue,
            FeeModelHandle::new(HistoricalFeeModel {
                clock,
                schedules: parsed,
            }),
        )
    })();
    result.map_err(|error| PyValueError::new_err(format!("{error:#}")))
}
