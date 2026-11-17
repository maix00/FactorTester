"""Fill-time Chinese futures commissions using NautilusTrader's FeeModel API.

TradeResearch owns the frozen exchange-rule history. NautilusTrader remains the
execution and accounting authority: this model supplies only the commission
for the actual fill. The caller must classify each fill as opening, closing,
or closing today's position from its order/position ledger. An ambiguous fill
is rejected rather than charged at an arbitrary rate.
"""

from __future__ import annotations

import hashlib
import json
from bisect import bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from itertools import pairwise
from typing import Any, Literal

import pandas as pd

from server.services.nautilus_bridge.trading_fields import (
    EffectiveRule,
    FrozenTradingFields,
    TradingFieldEvent,
    TradingFieldSource,
    iter_trading_field_timeline,
)
from tools.data.field_history import FieldHistoryProvider

FeeAction = Literal["open", "close", "close_today"]
FEE_FIELDS = (
    "OpenRatioByMoney", "OpenRatioByVolume",
    "CloseRatioByMoney", "CloseRatioByVolume",
    "CloseTodayRatioByMoney", "CloseTodayRatioByVolume",
)


def _event_ns(value: str | pd.Timestamp, timezone: str) -> int:
    at = pd.Timestamp(value)
    if pd.isna(at):
        raise ValueError("fee rule has no effective timestamp")
    if at.tz is None:
        at = at.tz_localize(timezone)
    return int(at.value)


@dataclass(frozen=True, slots=True)
class FeeRuleAt:
    effective_ns: int
    multiplier: Decimal
    rates: tuple[tuple[Decimal, Decimal], tuple[Decimal, Decimal],
                 tuple[Decimal, Decimal]]

    def commission(self, action: FeeAction, quantity: Decimal, price: Decimal) -> Decimal:
        if action not in {"open", "close", "close_today"}:
            raise ValueError(f"unknown fill action {action!r}")
        by_money, by_volume = self.rates[("open", "close", "close_today").index(action)]
        return price * quantity * self.multiplier * by_money + quantity * by_volume


def native_fee_schedule_payload(
    schedules: Mapping[str, tuple[FeeRuleAt, ...]],
) -> dict[str, list[tuple[int, str, tuple[tuple[str, str], ...]]]]:
    """Serialize physical-contract rules once at the native engine boundary."""
    return {
        instrument: [
            (rule.effective_ns, str(rule.multiplier), tuple(
                (str(money), str(volume)) for money, volume in rule.rates
            ))
            for rule in rules
        ]
        for instrument, rules in schedules.items()
    }


def native_fee_schedule_ref(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "fee-schedule:sha256:" + hashlib.sha256(encoded).hexdigest()


def fee_schedules_for_venues(
    venues: Iterable[Mapping[str, Any]], payload: object,
) -> dict[str, dict[str, tuple[FeeRuleAt, ...]]]:
    """Verify and decode the fee bytes retained in an immutable execution contract."""
    refs = {
        venue["name"]: fee["schedule_ref"]
        for venue in venues
        if (fee := venue["native_config"]["fee_model"])["type"] == "historical_schedule"
    }
    if payload is None and not refs:
        return {}
    if not isinstance(payload, Mapping) or set(payload) != set(refs):
        raise ValueError("frozen fee schedules must match the historical fee Venues")

    def exact_decimal(value: object) -> Decimal:
        if not isinstance(value, str) or len(value) > 64:
            raise ValueError("fee amounts must be exact decimal text")
        try:
            result = Decimal(value)
        except ArithmeticError as exc:
            raise ValueError("invalid decimal fee amount") from exc
        if not result.is_finite() or result < 0 or str(result) != value:
            raise ValueError("fee amount is outside the canonical native decimal range")
        _, digits, exponent = result.as_tuple()
        max_coefficient = 79228162514264337593543950335
        if (exponent < -28 or exponent > 28
                or int("".join(map(str, digits))) * 10**max(exponent, 0) > max_coefficient):
            raise ValueError("fee amount is outside the canonical native decimal range")
        return result

    def parse_rows(rows: object) -> tuple[FeeRuleAt, ...]:
        if not isinstance(rows, (list, tuple)) or not rows:
            raise ValueError("physical fee schedule is empty")
        rules: list[FeeRuleAt] = []
        for row in rows:
            if not isinstance(row, (list, tuple)) or len(row) != 3:
                raise ValueError("invalid historical fee row")
            at, raw_multiplier, rates = row
            if type(at) is not int or not 0 <= at < 2**64 or (rules and at <= rules[-1].effective_ns):
                raise ValueError("fee effective times must be strictly ordered Unix nanoseconds")
            multiplier = exact_decimal(raw_multiplier)
            if not multiplier or (rules and rules[-1].multiplier != multiplier):
                raise ValueError("physical fee schedule requires a constant positive multiplier")
            if not isinstance(rates, (list, tuple)) or len(rates) != 3:
                raise ValueError("fee row must define open, close, and close-today rates")
            parsed = []
            for rate in rates:
                if not isinstance(rate, (list, tuple)) or len(rate) != 2:
                    raise ValueError("fee rate requires notional and per-contract amounts")
                parsed.append((exact_decimal(rate[0]), exact_decimal(rate[1])))
            rules.append(FeeRuleAt(at, multiplier, (parsed[0], parsed[1], parsed[2])))
        return tuple(rules)

    result = {}
    for venue, ref in refs.items():
        contracts = payload[venue]
        if not isinstance(contracts, Mapping) or not contracts:
            raise ValueError(f"{venue} requires frozen physical fee schedules")
        schedules = {}
        for instrument, rows in contracts.items():
            if not isinstance(instrument, str) or not instrument.endswith(f".{venue}"):
                raise ValueError(f"historical fee schedule has an instrument outside {venue}")
            schedules[instrument] = parse_rows(rows)
        if native_fee_schedule_ref(native_fee_schedule_payload(schedules)) != ref:
            raise ValueError(f"{venue} fee schedule differs from the frozen ref")
        result[venue] = schedules
    return result


def freeze_fee_schedule(timeline: Iterable[FrozenTradingFields]) -> tuple[FeeRuleAt, ...]:
    """Compress streamed rule snapshots to fee changes without retaining bars."""
    instrument = None
    source = None
    result: list[FeeRuleAt] = []
    previous_fields = None
    previous_ns = None
    for entry in timeline:
        if source is None:
            instrument, source = entry.instrument, entry.source
        if entry.instrument != instrument or entry.source != source:
            raise ValueError("fee timeline mixes contracts or sources")
        effective_ns = _event_ns(entry.timestamp, source.timezone)
        if previous_ns is not None and effective_ns <= previous_ns:
            raise ValueError("fee timeline must be strictly time ordered")
        fields = {field.name: field for field in entry.fields}
        if previous_fields is not None:
            for name in FEE_FIELDS:
                if fields[name].value == previous_fields[name].value:
                    continue
                changed_at = fields[name].effective_timestamp
                if changed_at is None or _event_ns(changed_at, source.timezone) != effective_ns:
                    raise ValueError(
                        f"{name}: fee changed outside an exact replay boundary; "
                        "freeze a rule event at its authoritative effective timestamp"
                    )
        rule = FeeRuleAt(
            effective_ns,
            entry.value("VolumeMultiple"),
            (
                (entry.value("OpenRatioByMoney"), entry.value("OpenRatioByVolume")),
                (entry.value("CloseRatioByMoney"), entry.value("CloseRatioByVolume")),
                (entry.value("CloseTodayRatioByMoney"), entry.value("CloseTodayRatioByVolume")),
            ),
        )
        if result and rule.multiplier != result[0].multiplier:
            raise ValueError("contract multiplier changed within a fee timeline")
        if result and rule.rates == result[-1].rates:
            previous_fields = fields
            previous_ns = effective_ns
            continue
        result.append(rule)
        previous_fields = fields
        previous_ns = effective_ns
    if not result:
        raise ValueError("fee timeline is empty")
    return tuple(result)


def freeze_fee_schedule_from_history(
    *, source: TradingFieldSource, instrument: str,
    events: Iterable[TradingFieldEvent], provider: FieldHistoryProvider,
    rules: Iterable[EffectiveRule],
) -> tuple[FeeRuleAt, ...]:
    """Resolve only historical rule boundaries, scanning market events once.

    An exact effective timestamp becomes an independent rule event even when
    there is no market bar at that instant. A day-only change still fails
    closed in ``freeze_fee_schedule`` until a session boundary is supplied.
    """
    fields = ("VolumeMultiple", *FEE_FIELDS)
    boundaries = tuple(
        _event_ns(value, source.timezone)
        for value in provider.effective_timestamps(instrument, fields)
    )

    def sparse_events():
        previous_ns = None
        previous_day = None
        last_yielded_ns = None
        boundary_index = 0
        for event in events:
            current_ns = _event_ns(str(event.timestamp), source.timezone)
            if previous_ns is not None and current_ns <= previous_ns:
                raise ValueError("market events must be strictly time ordered")
            exact_boundary = False
            while boundary_index < len(boundaries) and boundaries[boundary_index] <= current_ns:
                boundary_ns = boundaries[boundary_index]
                boundary_index += 1
                if boundary_ns == current_ns:
                    exact_boundary = True
                    continue
                if previous_ns is None or boundary_ns <= previous_ns:
                    continue
                boundary = pd.Timestamp(boundary_ns, tz="UTC").tz_convert(source.timezone)
                yield TradingFieldEvent(boundary, event.trading_day)
                last_yielded_ns = boundary_ns
            if (previous_ns is None or event.trading_day != previous_day
                    or exact_boundary):
                yield event
                last_yielded_ns = current_ns
            previous_ns, previous_day = current_ns, event.trading_day
        if previous_ns is not None and last_yielded_ns != previous_ns:
            # Validate the last observed trading day and source coverage.
            yield event

    return freeze_fee_schedule(iter_trading_field_timeline(
        source=source, instrument=instrument, events=sparse_events(),
        provider=provider, rules=rules, fields=fields,
    ))


def make_nautilus_fee_model(
    schedule: tuple[FeeRuleAt, ...], *,
    clock: object,
    currency: str,
):
    """Use the pinned NautilusTrader extension point at the actual fill time.

    NautilusTrader supplies the pre-fill FIFO inventory allocation. Carried inventory is closed
    first; fees are then split across open, close-today and close-yesterday quantities at the
    historical rate effective at the fill timestamp. The adapter does not infer offsets from
    buy/sell direction alone.
    """
    from nautilus_trader.execution import FeeModel
    from nautilus_trader.model import Money

    if not schedule or any(a.effective_ns >= b.effective_ns
                           for a, b in pairwise(schedule)):
        raise ValueError("invalid effective-dated fee schedule")
    if not currency:
        raise ValueError("commission currency is required")
    boundaries = tuple(rule.effective_ns for rule in schedule)

    class HistoricalFeeModel(FeeModel):
        def _rule_at_fill(self):
            now_ns = int(clock.timestamp_ns())
            offset = bisect_right(boundaries, now_ns) - 1
            if offset < 0:
                raise ValueError("no historical fee rule effective at fill time")
            return schedule[offset]

        def get_commission(self, order, fill_quantity, fill_px, instrument):
            rule = self._rule_at_fill()
            amount = rule.commission(
                "open", Decimal(str(fill_quantity)), Decimal(str(fill_px)),
            )
            return Money.from_str(f"{amount} {currency}")

        def get_commission_with_position_context(
            self, order, fill_quantity, fill_px, instrument, underlying_px,
            open_qty, close_today_qty, close_yesterday_qty,
        ):
            rule = self._rule_at_fill()
            price = Decimal(str(fill_px))
            amount = (
                rule.commission("open", Decimal(str(open_qty)), price)
                + rule.commission("close_today", Decimal(str(close_today_qty)), price)
                + rule.commission("close", Decimal(str(close_yesterday_qty)), price)
            )
            return Money.from_str(f"{amount} {currency}")

    return HistoricalFeeModel()
