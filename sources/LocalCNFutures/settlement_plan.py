"""Plan official settlement over bound LocalCNFutures contract routes."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from server.services.nautilus_bridge.settlement_input import settlement_digest_scope, settlement_source_digest

from .contract_files import product_code_from_contract_uid
from .settlement import settlement_input
from .settlement_rules import active_rule_ref, read_rule_snapshot


def _route_coverage(inputs, *, start_ns, history_requirement, max_instruments, max_bars):
    import pyarrow.compute as pc
    import pyarrow.dataset as ds

    from .nautilus_catalog import _signal_selection, _signal_history_start

    ranges = set()
    for bound in inputs:
        requirement = bound.requirement
        path = requirement.product_ref
        if "/_products/" not in path:
            # Explicit physical paths restrict staging scope but cannot stand in for signals.
            product_code_from_contract_uid(path)
            continue
        selection = _signal_selection(path)
        ranges.add((
            selection["source_path"],
            requirement.start_ns,
            requirement.end_ns,
        ))
    contracts = set()
    observed_days = {}
    for source, first_ns, last_ns in sorted(ranges):
        expanded = _signal_history_start(
            source, start_ns=first_ns, anchor_ns=start_ns, requirement=history_requirement,
        )
        start_ms = (expanded + 999_999) // 1_000_000
        end_ms = last_ns // 1_000_000
        scanner = ds.dataset(source, format="parquet").scanner(
            columns=["contract_uid", "trading_day"],
            filter=(ds.field("trade_timestamp") >= start_ms) & (ds.field("trade_timestamp") <= end_ms),
            batch_size=4096, batch_readahead=0, fragment_readahead=0, use_threads=False,
        )
        source_contracts = set()
        source_days = set()
        for batch in scanner.to_batches():
            max_bars -= batch.num_rows
            if max_bars < 0:
                raise ValueError("settlement route scan exceeds the configured Bar budget")
            source_contracts.update(pc.unique(batch.column("contract_uid")).to_pylist())
            source_days.update(pc.unique(batch.column("trading_day")).to_pylist())
            if len(contracts | source_contracts) > max_instruments:
                raise ValueError("settlement route scan exceeds the instrument budget")
        if not source_contracts or None in source_contracts or None in source_days:
            raise ValueError("settlement route scan has missing physical identities or trading days")
        codes = {product_code_from_contract_uid(uid) for uid in source_contracts}
        if len(codes) != 1:
            raise ValueError("continuous settlement route changes its underlying product")
        code, = codes
        observed_days.setdefault(code, set()).update(
            day.date() if isinstance(day, datetime) else day for day in source_days
        )
        contracts.update(source_contracts)
    if not contracts:
        raise ValueError("settlement plan requires continuous execution routes")
    return contracts, observed_days


def freeze_settlement_plan(
    *, inputs, start_ns: int, end_ns: int, max_instruments: int, history_requirement=None,
):
    """Freeze source calendar, physical memberships and official price hashes together."""
    from . import TERM_STRUCTURE_PATH
    from .nautilus_catalog import _physical_lifecycle
    from server.services.nautilus_bridge.catalog_plan import configured_catalog_bar_budget

    rule_ref = active_rule_ref()
    contracts, observed_days = _route_coverage(
        inputs, start_ns=start_ns, history_requirement=history_requirement,
        max_instruments=max_instruments, max_bars=configured_catalog_bar_budget(),
    )
    calendars = read_rule_snapshot(rule_ref, frozenset(observed_days))
    for code, days in observed_days.items():
        calendar = calendars[code]
        formal_first = datetime.fromtimestamp(start_ns // 1_000_000_000, calendar.timezone).date()
        formal_last = datetime.fromtimestamp(end_ns // 1_000_000_000, calendar.timezone).date()
        if (formal_first < calendar.first_day or formal_last > calendar.last_day
                or any(day not in calendar.sessions for day in days if day >= formal_first)):
            raise ValueError(f"{code}: official settlement calendar does not cover the run")

    pins = {}
    instruments = {}
    days_by_contract = {}
    for uid in sorted(contracts):
        exchange, _, underlying, month = uid.split("|")
        instrument = f"{underlying}{month}.{exchange}"
        pins[instrument] = None
        lifecycle = _physical_lifecycle(uid)
        first_ns = max(start_ns, lifecycle["start_ts"] * 1_000_000)
        last_ns = min(end_ns, lifecycle["expiration_exclusive_ts"] * 1_000_000 - 1)
        calendar = calendars[product_code_from_contract_uid(uid)]
        cutoff = lifecycle.get("trading_end_ns")
        if cutoff is not None and first_ns <= last_ns:
            first_day = datetime.fromtimestamp(first_ns // 1_000_000_000, calendar.timezone).date()
            last_day = datetime.fromtimestamp(last_ns // 1_000_000_000, calendar.timezone).date()
            expiry_day = datetime.fromtimestamp(cutoff // 1_000_000_000, calendar.timezone).date()
            if first_day <= expiry_day <= last_day and (
                expiry_day not in calendar.sessions or calendar.session(uid, expiry_day).closed_ns != cutoff
            ):
                raise ValueError(f"{uid}: settlement calendar differs from the exchange's final trading session")
        days = calendar.settlement_days(uid, first_ns, last_ns)
        if days or (first_ns <= last_ns and calendar.eligible_during(uid, first_ns, last_ns)):
            instruments[uid] = instrument
            days_by_contract[uid] = days

    if instruments:
        path = Path(TERM_STRUCTURE_PATH).resolve(strict=True)
        with settlement_digest_scope():
            reader = settlement_input(
                source_path=path, source_sha256=settlement_source_digest(path), rule_set_ref=rule_ref,
                calendars=calendars, trading_days=frozenset().union(*days_by_contract.values()),
            )
            pins.update(reader.freeze_pins(
                instruments, start_ns=start_ns, end_ns=end_ns, trading_days_by_contract=days_by_contract,
            ))
    return {"rule_set_ref": rule_ref, "settlement_inputs": pins}
