"""Bind LocalCNFutures official daily prices to exchange calendar evidence."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from pathlib import Path

from server.services.nautilus_bridge.settlement_input import SettlementCatalogInput
from traderesearch_data.nautilus import CatalogSettlementPin

from .contract_files import EXCHANGE_SHORT_TO_ID
from .settlement_rules import ProductSettlementCalendar, read_rule_snapshot

_EXCHANGE_SUFFIXES = {exchange: suffix for suffix, exchange in EXCHANGE_SHORT_TO_ID.items()}


def product_code(contract_uid: str) -> str:
    parts = contract_uid.split("|")
    if len(parts) != 4 or parts[1] != "F" or parts[0] not in _EXCHANGE_SUFFIXES:
        raise ValueError("invalid LocalCNFutures settlement contract identity")
    return f"{parts[2]}.{_EXCHANGE_SUFFIXES[parts[0]]}"


def settlement_input(
    *, source_path: Path, source_sha256: str, rule_set_ref: str,
    calendars: Mapping[str, ProductSettlementCalendar], trading_days: frozenset[date],
) -> SettlementCatalogInput:
    def session(uid, day):
        return calendars[product_code(uid)].sessions[day]

    def rule_for_day(uid, day):
        rule = session(uid, day).rule
        if rule is None:
            raise ValueError(f"{uid}/{day}: settlement is ineligible under the frozen calendar")
        return rule

    def session_for_day(uid, day):
        entry = session(uid, day)
        return entry.opened, entry.closed

    return SettlementCatalogInput(
        source_path=source_path, source_sha256=source_sha256, rule_set_ref=rule_set_ref,
        product_codes=frozenset(calendars), trading_days=trading_days,
        rule_for_day=rule_for_day, session_for_day=session_for_day,
    )


def read_settlement_input(
    *, pin: CatalogSettlementPin, rule_set_ref: str, start_ns: int, end_ns: int,
) -> SettlementCatalogInput:
    """Resolve a frozen pin to the installed historical price and rule sources."""
    from . import TERM_STRUCTURE_PATH

    product = product_code(pin.contract_uid)
    calendars = read_rule_snapshot(rule_set_ref, frozenset({product}))
    days = frozenset(date.fromisoformat(day) for day in pin.trading_days)
    calendar = calendars[product]
    expected = frozenset(
        day for day, entry in calendar.sessions.items()
        if entry.settlement_ns is not None and start_ns <= entry.settlement_ns <= end_ns
    )
    if days != expected or (not days and not calendar.eligible_during(start_ns, end_ns)):
        raise ValueError("frozen settlement days differ from the official calendar window")
    return settlement_input(
        source_path=Path(TERM_STRUCTURE_PATH), source_sha256=pin.source_sha256,
        rule_set_ref=rule_set_ref, calendars=calendars, trading_days=days,
    )
