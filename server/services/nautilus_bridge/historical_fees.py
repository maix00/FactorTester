"""Freeze point-in-time commission inputs for Nautilus's native fill model."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

import pandas as pd

from server.services.nautilus_bridge.trading_fields import (
    TradingFieldSnapshot,
    TradingFieldEvent,
    TradingFieldSource,
    resolve_trading_field_values_at,
)
from traderesearch_data.rules import EffectiveTradingFieldProvider

FEE_FIELDS = (
    "OpenRatioByMoney", "OpenRatioByVolume",
    "CloseRatioByMoney", "CloseRatioByVolume",
    "CloseTodayRatioByMoney", "CloseTodayRatioByVolume",
)


def _event_ns(value: str | datetime | pd.Timestamp, timezone: str) -> int:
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


def historical_fee_schedule_refs(venues: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    return {
        venue["name"]: fee["schedule_ref"]
        for venue in venues
        if (fee := venue["native_config"]["fee_model"])["type"] == "historical_schedule"
    }


def fee_schedules_for_venues(
    venues: Iterable[Mapping[str, Any]], payload: object, *, allow_bound_source: bool = False,
) -> dict[str, dict[str, tuple[FeeRuleAt, ...]]]:
    """Verify explicit schedules and validate refs for tables supplied by the bound node."""
    refs = historical_fee_schedule_refs(venues)
    payload = {} if payload is None else payload
    if not isinstance(payload, Mapping) or set(payload) - refs.keys():
        raise ValueError("frozen fee schedules must match the historical fee Venues")
    missing = refs.keys() - payload.keys()
    if missing and (
        not allow_bound_source or any(
            not re.fullmatch(r"fee-schedule:sha256:[0-9a-f]{64}", refs[venue]) for venue in missing
        )
    ):
        raise ValueError("historical fees need a frozen table or a content ref on a bound execution node")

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
    for venue, contracts in payload.items():
        ref = refs[venue]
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


def freeze_fee_schedule(timeline: Iterable[TradingFieldSnapshot]) -> tuple[FeeRuleAt, ...]:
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
    events: Iterable[TradingFieldEvent], provider: EffectiveTradingFieldProvider,
) -> tuple[FeeRuleAt, ...]:
    """Resolve only historical rule boundaries, scanning market events once.

    An exact effective timestamp becomes an independent rule event even when
    there is no market bar at that instant. A day-only change still fails
    closed in ``freeze_fee_schedule`` until a session boundary is supplied.
    """
    fields = ("VolumeMultiple", *FEE_FIELDS)
    all_boundaries = getattr(provider, "effective_rule_boundaries", None)
    if all_boundaries is None:
        exact_times = provider.effective_timestamps(instrument, fields)
        trading_days = None
    else:
        exact_times, trading_days = all_boundaries(instrument, fields)
    boundaries = tuple(_event_ns(value, source.timezone) for value in exact_times)

    def sparse_events():
        previous_ns = None
        previous_day = None
        last_yielded_ns = None
        boundary_index = 0
        day_index = 0
        for event in events:
            current_ns = _event_ns(event.timestamp, source.timezone)
            if previous_ns is not None and current_ns <= previous_ns:
                raise ValueError("market events must be strictly time ordered")
            day_boundary = event.trading_day != previous_day
            if trading_days is not None:
                if previous_day is not None and event.trading_day < previous_day:
                    raise ValueError("physical fee trading days must be ordered")
                next_index = day_index
                while next_index < len(trading_days) and trading_days[next_index] <= event.trading_day:
                    next_index += 1
                day_boundary = next_index != day_index
                day_index = next_index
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
            if previous_ns is None or day_boundary or exact_boundary:
                yield event
                last_yielded_ns = current_ns
            previous_ns, previous_day = current_ns, event.trading_day
        if previous_ns is not None and last_yielded_ns != previous_ns:
            # Validate the last observed trading day and source coverage.
            yield event

    return freeze_fee_schedule(
        resolve_trading_field_values_at(
            source=source, instrument=instrument, event=event,
            provider=provider, fields=fields,
        )
        for event in sparse_events()
    )
