"""Resolve frozen settlement policy against physical catalog inputs."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
import re
from typing import Any

import pandas as pd

from ..catalog import catalog_settlement_stream_manifest, validate_catalog_settlement_records
from ..config import FrozenExecutionPlan, UnsupportedExecutionConfig

_FIELD = "instrument_execution_policy.daily_settlement"


@dataclass(frozen=True, slots=True)
class SettlementReplay:
    eligibility: Mapping[str, bool]
    enabled_ids: tuple[str, ...]


def validate_settlement_pins(pins: Mapping[str, dict[str, Any] | None] | None) -> None:
    """Check the frozen input manifest before resolving or reading data sources."""
    if pins is None:
        return
    if not isinstance(pins, Mapping):
        raise UnsupportedExecutionConfig(_FIELD, "frozen settlement inputs must map physical instrument identities")
    for instrument_id, pin in pins.items():
        if not isinstance(instrument_id, str) or not instrument_id.strip():
            raise UnsupportedExecutionConfig(_FIELD, "invalid frozen settlement instrument identity")
        if pin is None:
            continue
        if (not isinstance(pin, Mapping) or set(pin) != {
            "contract_uid", "source_sha256", "trading_days", "settlement_records_sha256",
        } or not isinstance(pin["contract_uid"], str) or not pin["contract_uid"].strip()):
            raise UnsupportedExecutionConfig(_FIELD, f"invalid settlement pin for {instrument_id}")
        for key in ("source_sha256", "settlement_records_sha256"):
            value = pin[key]
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise UnsupportedExecutionConfig(_FIELD, f"invalid frozen settlement hash for {instrument_id}")
        days = pin["trading_days"]
        try:
            if not isinstance(days, list) or not days or sorted(set(days)) != days:
                raise ValueError
            if any(date.fromisoformat(day).isoformat() != day for day in days):
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise UnsupportedExecutionConfig(_FIELD, f"invalid frozen settlement dates for {instrument_id}") from exc


def resolve_settlement_instruments(
    plan: FrozenExecutionPlan,
    instruments_by_strategy: Mapping[str, Sequence[Any]],
    catalog_rows: Sequence[tuple],
    pins: Mapping[str, dict[str, Any] | None] | None,
) -> SettlementReplay | None:
    """Return physical eligibility after checking the immutable source pins.

    A null pin is explicit ineligibility under the frozen exchange rules. A
    missing pin means planning did not supply exchange-rule evidence.
    """
    validate_settlement_pins(pins)
    policy = plan.instrument_execution_policy
    if not policy.requires_daily_settlement_adapter:
        if pins is not None:
            raise UnsupportedExecutionConfig(_FIELD, "settlement inputs were supplied for a disabled policy")
        return None

    scopes_by_strategy = {
        str(route["strategy_id"]): tuple(route["product_scope_refs"])
        for route in plan.strategy_venue_bindings
    }
    ids = {
        str(instrument.id) for instruments in instruments_by_strategy.values()
        for instrument in instruments
    }
    if not isinstance(pins, Mapping) or set(pins) != ids:
        raise UnsupportedExecutionConfig(_FIELD, "frozen settlement inputs must cover every physical instrument")
    eligibility = {instrument_id: pin is not None for instrument_id, pin in pins.items()}
    decisions: dict[str, bool] = {}
    for strategy, instruments in instruments_by_strategy.items():
        for instrument in instruments:
            instrument_id = str(instrument.id)
            enabled = policy.resolve_for_instrument(
                instrument_id,
                product_scope_refs=scopes_by_strategy[strategy],
                daily_settlement_eligible=eligibility[instrument_id],
            )["daily_settlement_enabled"] is True
            if decisions.setdefault(instrument_id, enabled) != enabled:
                raise UnsupportedExecutionConfig(_FIELD, f"strategies sharing {instrument_id} disagree on settlement")

    unmatched = dict(policy.daily_settlement_instrument_overrides).keys() - ids
    if unmatched:
        raise UnsupportedExecutionConfig(_FIELD, "settlement overrides reference unknown instruments")
    run_start_ns = pd.Timestamp(plan.start_utc).value
    run_end_ns = pd.Timestamp(plan.end_utc).value
    catalogs_by_id: dict[str, list[dict]] = {}
    for _folder, _catalog, receipt, instrument in catalog_rows:
        catalogs_by_id.setdefault(str(instrument.id), []).append(receipt)
    for instrument_id, enabled in decisions.items():
        if not enabled:
            continue
        pin = pins[instrument_id]
        matching = catalogs_by_id.get(instrument_id, ())
        if len(matching) != 1:
            raise UnsupportedExecutionConfig(_FIELD, f"expected one frozen settlement catalog for {instrument_id}")
        receipt = matching[0]
        records = validate_catalog_settlement_records(receipt)
        actual = catalog_settlement_stream_manifest(receipt, records)
        if actual != {**pin, "rule_set_ref": policy.settlement_rule_set_ref}:
            raise UnsupportedExecutionConfig(_FIELD, f"settlement catalog differs from its frozen input for {instrument_id}")
        if records[0]["event_ns"] < run_start_ns:
            raise UnsupportedExecutionConfig(_FIELD, f"settlement event is before the frozen run for {instrument_id}")
        if records[-1]["event_ns"] > run_end_ns:
            raise UnsupportedExecutionConfig(_FIELD, f"settlement event is after the frozen run for {instrument_id}")
    return SettlementReplay(eligibility, tuple(sorted(key for key, enabled in decisions.items() if enabled)))


def verify_catalog_settlement_events(
    folder: Path, catalog: Any, receipt: dict, records: tuple[dict[str, str | int], ...],
) -> None:
    """Match the hash-verified native close files to the official price and clock rows."""
    import pyarrow.parquet as pq
    from nautilus_trader.model import InstrumentCloseType, NautilusDataType

    instrument_id = receipt["instrument_id"]
    files = [
        folder / item["path"]
        for item in receipt["catalog_files"]
        if item["type_name"] == "InstrumentClose"
    ]
    message = f"native settlement events differ from the frozen receipt for {instrument_id}"
    # Bound the native query by the expected daily event count before decoding.
    count = 0
    for path in files:
        count += pq.read_metadata(path).num_rows
        if count > len(records):
            raise ValueError(message)
    if count != len(records):
        raise ValueError(message)

    events = catalog.query(NautilusDataType.InstrumentClose, files=[str(path) for path in files])
    if len(events) != len(records):
        raise ValueError(message)
    for event, record in zip(events, records, strict=True):
        if (str(event.instrument_id) != instrument_id
                or event.close_type != InstrumentCloseType.DAILY_SETTLEMENT
                or event.ts_init != record["event_ns"]
                or event.ts_event != record["event_ns"]
                or event.close_price.as_decimal() != Decimal(record["settlement_price"])):
            raise ValueError(message)
