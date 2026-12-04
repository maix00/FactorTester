"""Freeze source-owned fee notices using the clock of a verified physical catalog."""

from collections.abc import Iterable, Iterator, Mapping
from datetime import date
from typing import Any

import pandas as pd

from traderesearch_data.execution import BundleInstallation
from traderesearch_data.rules import EffectiveTradingFieldProvider

from .historical_fees import FeeRuleAt, freeze_fee_schedule_from_history
from .trading_fields import (
    HistoricalTradingFieldBinding, TradingFieldEvent, bind_trading_fields_from_catalog,
)


def _catalog_clock(receipt: Mapping[str, Any]) -> Iterator[TradingFieldEvent]:
    sessions = receipt.get("session_summaries")
    if not isinstance(sessions, (list, tuple)) or not sessions:
        raise ValueError("physical fee catalog has no observed trading sessions")
    previous_end, previous_day = -1, date.min
    bar_count = 0
    for session in sessions:
        if not isinstance(session, Mapping) or set(session) != {
            "start_ns", "end_ns", "trading_day", "bar_count",
        }:
            raise ValueError("physical fee catalog has an invalid trading session")
        start, end, count = session["start_ns"], session["end_ns"], session["bar_count"]
        day = date.fromisoformat(session["trading_day"])
        if (type(start) is not int or type(end) is not int or type(count) is not int
                or not previous_end < start < end or previous_day >= day or count < 1):
            raise ValueError("physical fee catalog trading sessions must be ordered and distinct")
        if previous_end == -1 and not start < receipt["first_event_ns"] <= end:
            raise ValueError("physical fee catalog start is outside its first trading session")
        yield TradingFieldEvent(pd.Timestamp(start, tz="UTC"), day)
        yield TradingFieldEvent(pd.Timestamp(end, tz="UTC"), day)
        previous_end, previous_day = end, day
        bar_count += count
    if previous_end != receipt["last_event_ns"] or bar_count != receipt["selected_count"]:
        raise ValueError("physical fee catalog trading sessions do not cover its selected bars")


def freeze_catalog_fee_schedule(
    *, binding: HistoricalTradingFieldBinding, receipt: Mapping[str, Any],
) -> tuple[FeeRuleAt, ...]:
    """Prepare the fee table from a previously verified physical market receipt."""
    if receipt.get("member_id") != binding.source.member_key:
        raise ValueError("physical fee catalog and historical rules must bind the same market member")
    instrument = receipt.get("instrument_id")
    if not isinstance(instrument, str) or not instrument or not receipt.get("contract_uid"):
        raise ValueError("physical fee catalog has no contract identity")
    if not isinstance(binding.provider, EffectiveTradingFieldProvider):
        raise ValueError(f"{binding.provider_ref} does not expose effective fee boundaries")
    return freeze_fee_schedule_from_history(
        source=binding.source, instrument=instrument,
        events=_catalog_clock(receipt), provider=binding.provider,
    )


def freeze_fees_from_bound_catalogs(
    receipts: Iterable[Mapping[str, Any]], *, binding: Mapping[str, Any],
) -> dict[str, tuple[FeeRuleAt, ...]]:
    """Read fee history only from the installations authorized for these receipts."""
    from .source_registry import from_server_sources

    declared = {}
    target = binding["target"]
    for row in binding["inputs"]:
        installation = BundleInstallation(**row["offer"]["installation"])
        runtime = row["runtime_adapter"]
        member = runtime["member_key"]
        if (installation.authority != target["manager_id"] or installation.node_id != target["node_id"]
                or row["source_ref"] != installation.source_ref(member)
                or row["offer"]["member_id"] != member):
            raise ValueError("fee source differs from the authorized execution binding")
        key = (installation.installation_ref, member)
        definition = (installation, runtime["adapter_id"], runtime["frequency"])
        if declared.setdefault(key, definition) != definition:
            raise ValueError("inconsistent fee source installation definitions")

    registry = from_server_sources()
    histories = {}
    schedules = {}
    for receipt in receipts:
        key = (receipt["source_installation_ref"], receipt["member_id"])
        definition = declared.get(key)
        if definition is None:
            raise ValueError("physical fee catalog is outside the selected source installations")
        installation, adapter_id, frequency = definition
        if (receipt["source_manager_id"] != installation.authority
                or receipt["source_node_id"] != installation.node_id
                or receipt["bundle_id"] != installation.bundle_id
                or receipt["bundle_version"] != installation.bundle_version
                or receipt["bundle_fingerprint"] != installation.bundle_fingerprint):
            raise ValueError("physical fee catalog differs from the selected installation")
        if key not in histories:
            histories[key] = bind_trading_fields_from_catalog(
                registry.resolve_installed_member(
                    key[1], installation=installation, adapter_id=adapter_id, frequency=frequency,
                ),
            )
        instrument = receipt["instrument_id"]
        if instrument in schedules:
            raise ValueError(f"multiple bound fee clocks for {instrument}")
        schedules[instrument] = freeze_catalog_fee_schedule(
            binding=histories[key], receipt=receipt,
        )
    return schedules
