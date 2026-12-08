"""Atomic, bounded NT Parquet catalog staging for one frozen futures contract.

The caller resolves historical instrument metadata and an exact source
window.  A successful receipt freezes source bytes and emitted bar values;
it does not imply that a mutable upstream data service can reproduce them.
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import re
import shutil
import sys
import tempfile
import time
from bisect import bisect_right
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Iterator

from server.jobs.assurance import canonical_hash
from server.services.nautilus_bridge.market_data import (
    FuturesContractSpec,
    MarketBar,
    iter_daily_bars,
    iter_minute_bars,
    to_nautilus_bar,
    to_nautilus_daily_settlement,
    to_nautilus_instrument,
)
from server.services.nautilus_bridge.settlement_input import (
    SettlementCatalogInput, settlement_record_payload,
)
from server.services.nautilus_bridge.version import NAUTILUS_VERSION
from traderesearch_data.nautilus import ContinuousAdjustmentPolicy


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _peak_rss_bytes() -> int:
    # macOS ru_maxrss is bytes, Linux ru_maxrss is KiB.
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value * (1024 if sys.platform.startswith("linux") else 1))


def _bar_digest_line(bar: MarketBar) -> bytes:
    fields = (
        bar.contract_uid, str(bar.clock.interval_open_ns),
        str(bar.clock.interval_end_ns), str(bar.clock.available_at_ns),
        str(bar.open), str(bar.high), str(bar.low), str(bar.close),
        str(bar.volume), str(bar.open_interest),
    )
    return ("|".join(fields) + "\n").encode("utf-8")


def _assert_readback(catalog, bar_type, source_bars: list[MarketBar]) -> None:
    """Query only the just-written window; compare every value and clock."""
    read = catalog.query_bars(
        identifiers=[str(bar_type)],
        start=source_bars[0].clock.available_at_ns,
        end=source_bars[-1].clock.available_at_ns,
    )
    if len(read) != len(source_bars):
        raise ValueError(f"catalog readback count {len(read)} != {len(source_bars)}")
    for expected, actual in zip(source_bars, read, strict=True):
        if (actual.ts_event != expected.clock.interval_end_ns
                or actual.ts_init != expected.clock.available_at_ns):
            raise ValueError("catalog readback clock mismatch")
        for name in ("open", "high", "low", "close", "volume"):
            if Decimal(str(getattr(actual, name))) != getattr(expected, name):
                raise ValueError(f"catalog readback {name} mismatch")


@dataclass(frozen=True)
class CatalogReceipt:
    schema_version: int
    engine: str
    instrument_id: str
    contract_uid: str
    bar_type: str
    source_path: str
    source_bytes: int
    source_mtime_ns: int
    source_sha256: str
    metadata_provenance: str
    selected_count: int
    first_event_ns: int
    last_event_ns: int
    first_available_ns: int
    last_available_ns: int
    selected_bars_sha256: str
    catalog_files: tuple[dict[str, str | int], ...]
    elapsed_ms: float
    process_peak_rss_bytes: int
    max_batch_bars: int
    session_summaries: tuple[dict[str, str | int], ...] = ()
    settlement_records: tuple[dict[str, str | int], ...] = ()
    settlement_input: dict[str, str] | None = None
    bundle_id: str = ""
    bundle_version: str = ""
    bundle_fingerprint: str = ""
    member_id: str = ""
    source_manager_id: str = ""
    source_node_id: str = ""
    source_installation_ref: str = ""
    source_ordinal_start: int | None = None
    selected_clock_sha256: str = ""
    trading_day_closes: tuple[dict[str, str | int], ...] = ()
    trading_end_ns: int | None = None


@dataclass(frozen=True)
class SignalCatalogReceipt:
    """Frozen Parquet output for one non-tradable source signal projection."""

    schema_version: int
    engine: str
    instrument_id: str
    signal_product_ref: str
    series_ref: str
    price_basis: str
    bar_type: str
    source_path: str
    source_bytes: int
    source_mtime_ns: int
    source_sha256: str
    selected_count: int
    first_event_ns: int
    last_event_ns: int
    first_available_ns: int
    last_available_ns: int
    selected_bars_sha256: str
    catalog_files: tuple[dict[str, str | int], ...]
    route_observations: tuple[dict[str, object], ...]
    elapsed_ms: float
    process_peak_rss_bytes: int
    max_batch_bars: int
    bundle_id: str = ""
    bundle_version: str = ""
    bundle_fingerprint: str = ""
    member_id: str = ""
    source_ordinal_start: int | None = None
    selected_clock_sha256: str = ""
    session_summaries: tuple[dict[str, str | int], ...] = ()
    source_manager_id: str = ""
    source_node_id: str = ""
    source_installation_ref: str = ""
    source_product_ref: str = ""
    last_source_available_ns: int | None = None
    adjustment_policy: ContinuousAdjustmentPolicy = field(
        default_factory=ContinuousAdjustmentPolicy.default,
    )


@dataclass(frozen=True)
class SignalCatalogWriteRequest:
    """Identity and output destination for one projection of a shared source scan."""

    target_dir: Path
    signal_product_ref: str
    series_ref: str
    price_basis: str
    bundle_id: str = ""
    bundle_version: str = ""
    bundle_fingerprint: str = ""
    member_id: str = ""
    source_manager_id: str = ""
    source_node_id: str = ""
    source_installation_ref: str = ""
    source_product_ref: str = ""
    adjustment_policy: ContinuousAdjustmentPolicy = field(
        default_factory=ContinuousAdjustmentPolicy.default,
    )


from traderesearch_data.shared_cache import batch_input_budget


@batch_input_budget
def _stage_contract_catalog(
    source_path: str | Path, target_dir: str | Path, *,
    contract_uid: str, instrument_spec: FuturesContractSpec,
    start_ns: int, end_ns: int,
    bars: Iterator[MarketBar], bar_type_suffix: str,
    batch_bars: int = 4_096, max_bars: int = 100_000,
    bundle_id: str = "", bundle_version: str = "",
    bundle_fingerprint: str = "", member_id: str = "",
    source_manager_id: str = "", source_node_id: str = "",
    source_installation_ref: str = "",
    source_row_ordinals: bool = False,
    settlement_input: SettlementCatalogInput | None = None,
    trading_end_ns: int | None = None,
) -> CatalogReceipt:
    """Shared bounded NT writer for one source-owned Bar contract.

    A new sibling staging directory is renamed only after every chunk can be
    read back.  Neither the source nor an existing target is modified.  The
    source is opened via projected Arrow batches; never ``add_data(all_bars)``.
    """
    if start_ns > end_ns or batch_bars < 1 or max_bars < 1:
        raise ValueError("invalid window or batch budget")
    if trading_end_ns is not None and (
        type(trading_end_ns) is not int
        or not instrument_spec.activation_ns <= trading_end_ns <= instrument_spec.expiration_ns
    ):
        raise ValueError("trading end must be inside the frozen instrument lifecycle")
    source = Path(source_path).resolve(strict=True)
    target = Path(target_dir).resolve()
    if target.exists():
        raise FileExistsError(target)
    if not target.parent.is_dir():
        raise FileNotFoundError(target.parent)
    if source.is_dir():
        raise ValueError("source must be one contract parquet file")

    from nautilus_trader import __version__ as nt_version
    from nautilus_trader.model import BarType
    from nautilus_trader.persistence import ParquetDataCatalog

    if nt_version != NAUTILUS_VERSION:
        raise RuntimeError(f"NautilusTrader pin mismatch: {nt_version}")
    instrument = to_nautilus_instrument(instrument_spec)
    bar_type = BarType.from_str(f"{instrument.id}-{bar_type_suffix}")
    started = time.perf_counter()
    initial_stat = source.stat()
    source_hash = _sha256_file(source)
    staged = Path(tempfile.mkdtemp(prefix=f".{target.name}-staging-", dir=target.parent))
    try:
        catalog = ParquetDataCatalog(str(staged))
        catalog.write_instruments([instrument])
        selected_hash = hashlib.sha256()
        selected_clock = hashlib.sha256()
        first: MarketBar | None = None
        last: MarketBar | None = None
        selected_count = 0
        settlement_records: list[dict[str, str | int]] = []
        settlement_events = []
        trading_day_closes: list[dict[str, str | int]] = []
        batch: list[MarketBar] = []
        from server.services.nautilus_bridge.session_calendar import TradingSessionSummary
        session_summary = TradingSessionSummary()

        def flush() -> None:
            if not batch:
                return
            catalog.write_bars([
                to_nautilus_bar(bar, bar_type, instrument_spec=instrument_spec)
                for bar in batch
            ])
            _assert_readback(catalog, bar_type, batch)
            batch.clear()

        def record_settlement(day: date, timestamp_ns: int, price: Decimal) -> None:
            settlement_records.append(settlement_record_payload(contract_uid, day, timestamp_ns, price))

        for bar in bars:
            if not isinstance(bar, MarketBar):
                raise TypeError("continuous roll marker cannot enter contract catalog")
            if bar.contract_uid != contract_uid:
                raise ValueError(f"unexpected contract UID: {bar.contract_uid}")
            if bar.instrument_code != instrument_spec.instrument_code:
                raise ValueError(f"instrument code mismatch: {bar.instrument_code}")
            selected_count += 1
            if selected_count > max_bars:
                raise ValueError("selected window exceeds explicit max_bars budget")
            selected_hash.update(_bar_digest_line(bar))
            selected_clock.update(int(bar.clock.interval_end_ns).to_bytes(8, 'big', signed=True))
            if settlement_input is None and bar.settlement_price is not None:
                record_settlement(bar.trading_day, bar.clock.interval_end_ns, bar.settlement_price)
            session_summary.add(bar.trading_day, bar.clock.interval_open_ns,
                                bar.clock.interval_end_ns)
            if last is not None and last.trading_day != bar.trading_day:
                trading_day_closes.append({
                    "trading_day": last.trading_day.isoformat(),
                    "last_available_ns": last.clock.available_at_ns,
                    "close_price": str(last.close),
                })
            if first is None:
                first = bar
            last = bar
            batch.append(bar)
            if len(batch) == batch_bars:
                flush()
        flush()
        if first is None or last is None:
            raise ValueError("source contains no bars in selected window")
        sessions = session_summary.sessions()
        if settlement_input is not None:
            by_day = {session.trading_day: session for session in sessions}
            ordered_days = sorted(by_day)
            for record in settlement_input.records(
                contract_uid=contract_uid, instrument_id=str(instrument.id),
                start_ns=start_ns, end_ns=end_ns,
            ):
                session = by_day.get(record.trading_day)
                if session is not None and record.timestamp_ns < session.end_ns:
                    raise ValueError(
                        f"{contract_uid}/{record.trading_day}: settlement precedes the final source Bar",
                    )
                if session is not None and record.session_close_ns < session.end_ns:
                    raise ValueError(
                        f"{contract_uid}/{record.trading_day}: source Bar exceeds the frozen contract close",
                    )
                next_day = bisect_right(ordered_days, record.trading_day)
                if (next_day < len(ordered_days)
                        and record.timestamp_ns >= by_day[ordered_days[next_day]].start_ns):
                    raise ValueError(
                        f"{contract_uid}/{record.trading_day}: settlement overlaps the next trading session",
                    )
                settlement_events.append(to_nautilus_daily_settlement(
                    record, instrument=instrument, instrument_spec=instrument_spec,
                ))
                record_settlement(record.trading_day, record.timestamp_ns, record.settlement_price)
        if settlement_events:
            catalog.write_instrument_closes(settlement_events)
        if trading_end_ns is not None and start_ns <= trading_end_ns <= end_ns:
            from nautilus_trader.model import InstrumentStatus, MarketStatusAction

            # Replay registers Bar streams first for equal timestamps. Close
            # after the final Bar and before the later continuous signal.
            catalog.write_instrument_statuses([InstrumentStatus(
                instrument.id, MarketStatusAction.CLOSE, trading_end_ns, trading_end_ns,
                reason="final trading session ended", is_trading=False, is_quoting=False,
            )])
        else:
            trading_end_ns = None
        final_stat = source.stat()
        if (initial_stat.st_size, initial_stat.st_mtime_ns) != (
            final_stat.st_size, final_stat.st_mtime_ns
        ):
            raise RuntimeError("source changed while catalog was staged")

        import pyarrow.parquet as pq
        files = tuple({
            "path": file.relative_to(staged).as_posix(),
            "bytes": file.stat().st_size,
            "sha256": _sha256_file(file),
            "type_name": (pq.read_schema(file).metadata or {}).get(b"type_name", b"").decode(),
        } for file in sorted(staged.rglob("*.parquet")))
        receipt = CatalogReceipt(
            schema_version=1, engine=f"NautilusTrader {nt_version}",
            instrument_id=str(instrument.id), contract_uid=contract_uid,
            bar_type=str(bar_type), source_path=str(source),
            source_bytes=initial_stat.st_size, source_mtime_ns=initial_stat.st_mtime_ns,
            source_sha256=source_hash,
            metadata_provenance=instrument_spec.provenance,
            selected_count=selected_count,
            first_event_ns=first.clock.interval_end_ns,
            last_event_ns=last.clock.interval_end_ns,
            first_available_ns=first.clock.available_at_ns,
            last_available_ns=last.clock.available_at_ns,
            selected_bars_sha256=selected_hash.hexdigest(),
            source_ordinal_start=first.row_number - 1 if source_row_ordinals else None,
            selected_clock_sha256=selected_clock.hexdigest(),
            catalog_files=files,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
            process_peak_rss_bytes=_peak_rss_bytes(), max_batch_bars=batch_bars,
            session_summaries=tuple({
                "trading_day": item.trading_day.isoformat(),
                "start_ns": item.start_ns, "end_ns": item.end_ns,
                "bar_count": item.bar_count,
            } for item in sessions),
            settlement_records=tuple(settlement_records),
            trading_day_closes=tuple(trading_day_closes),
            trading_end_ns=trading_end_ns,
            settlement_input=settlement_input.manifest() if settlement_input else None,
            bundle_id=bundle_id, bundle_version=bundle_version,
            bundle_fingerprint=bundle_fingerprint, member_id=member_id,
            source_manager_id=source_manager_id, source_node_id=source_node_id,
            source_installation_ref=source_installation_ref,
        )
        receipt_path = staged / "factor_tester_catalog_receipt.json"
        manifest = asdict(receipt)
        if receipt.trading_end_ns is None:
            manifest.pop("trading_end_ns")
        receipt_path.write_text(json.dumps(manifest, ensure_ascii=False,
                                          sort_keys=True, indent=2) + "\n", encoding="utf-8")
        os.replace(staged, target)
        return receipt
    except Exception:
        shutil.rmtree(staged)
        raise


def load_catalog_settlement_records(
    catalog_dir: str | Path, *, contract_uid: str,
) -> tuple[dict[str, str | int], ...]:
    """Read the persisted DAY1 settlement observations for one staged catalog."""
    folder = Path(catalog_dir)
    receipt = json.loads((folder / "factor_tester_catalog_receipt.json").read_text())
    if receipt.get("contract_uid") != contract_uid:
        raise ValueError("catalog settlement identity differs from requested contract")
    return validate_catalog_settlement_records(receipt)


def validate_catalog_settlement_records(receipt: dict) -> tuple[dict[str, str | int], ...]:
    """Validate ordered close-event metadata before opening its native stream."""
    records = receipt.get("settlement_records") or ()
    if not isinstance(records, (list, tuple)):
        raise ValueError("catalog settlement records must be an array")
    contract_uid = receipt.get("contract_uid")
    previous_day = date.min
    previous_time = 0
    for item in records:
        if not isinstance(item, dict) or not contract_uid or item.get("contract_uid") != contract_uid:
            raise ValueError("settlement record belongs to another contract")
        try:
            trading_day = date.fromisoformat(item["trading_day"])
            price = Decimal(item["settlement_price"])
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ValueError("settlement record has an invalid trading day or price") from exc
        timestamp = item.get("event_ns")
        if type(timestamp) is not int or timestamp <= previous_time or trading_day <= previous_day:
            raise ValueError("settlement records must advance by event time and trading day")
        if not price.is_finite() or price <= 0:
            raise ValueError("settlement price must be finite and positive")
        previous_day, previous_time = trading_day, timestamp
    return tuple(records)


def same_physical_catalog(first: dict, second: dict) -> bool:
    """Compare native payloads before one contract tape represents two sources."""
    required = (
        "contract_uid", "instrument_id", "bar_type", "selected_count",
        "selected_bars_sha256", "selected_clock_sha256",
        "first_available_ns", "last_available_ns",
    )
    if any(not first.get(key) or first[key] != second.get(key) for key in required):
        return False
    if any(first.get(key) != second.get(key) for key in (
        "session_summaries", "settlement_records", "settlement_input", "trading_end_ns",
    )):
        return False

    def payloads(receipt):
        files = receipt.get("catalog_files") or ()
        return sorted((row["type_name"], row["bytes"], row["sha256"]) for row in files)

    first_files = payloads(first)
    return bool(first_files) and first_files == payloads(second)


def catalog_settlement_stream_manifest(receipt: dict, records: tuple) -> dict[str, object]:
    """Project only the source and calendar identities needed by the worker."""
    source = receipt.get("settlement_input")
    if not isinstance(source, dict):
        return {}
    source_sha = source.get("source_sha256")
    rule_ref = source.get("rule_set_ref")
    if (not isinstance(source_sha, str) or re.fullmatch(r"[0-9a-f]{64}", source_sha) is None
            or not isinstance(rule_ref, str) or not rule_ref.strip()):
        return {}
    return {
        "contract_uid": receipt.get("contract_uid"),
        "source_sha256": source_sha,
        "rule_set_ref": rule_ref,
        "trading_days": [row["trading_day"] for row in records],
        "settlement_records_sha256": canonical_hash(records),
    }


def stage_contract_minute_catalog(
    source_path: str | Path, target_dir: str | Path, *,
    contract_uid: str, instrument_spec: FuturesContractSpec,
    start_ns: int, end_ns: int,
    batch_bars: int = 4_096, max_bars: int = 100_000,
    bundle_id: str = "", bundle_version: str = "",
    bundle_fingerprint: str = "", member_id: str = "",
    source_manager_id: str = "", source_node_id: str = "",
    source_installation_ref: str = "",
    settlement_input: SettlementCatalogInput | None = None,
    trading_end_ns: int | None = None,
) -> CatalogReceipt:
    """Write one contract's unadjusted MIN1 bars in bounded NT batches."""
    last_bar_ns = end_ns if trading_end_ns is None else min(end_ns, trading_end_ns)
    return _stage_contract_catalog(
        source_path, target_dir, contract_uid=contract_uid,
        instrument_spec=instrument_spec, start_ns=start_ns, end_ns=end_ns,
        bars=iter_minute_bars(Path(source_path), start_ns=start_ns, end_ns=last_bar_ns,
                              batch_size=batch_bars, expected_contract_uid=contract_uid),
        bar_type_suffix="1-MINUTE-LAST-EXTERNAL",
        batch_bars=batch_bars, max_bars=max_bars,
        bundle_id=bundle_id, bundle_version=bundle_version,
        bundle_fingerprint=bundle_fingerprint, member_id=member_id,
        source_manager_id=source_manager_id, source_node_id=source_node_id,
        source_installation_ref=source_installation_ref,
        settlement_input=settlement_input, trading_end_ns=trading_end_ns,
        source_row_ordinals=True,
    )


# Publish the signal after the physical Bar at the same market timestamp.
SIGNAL_PUBLICATION_DELAY_NS = 1


def _to_nautilus_signal_bar(bar: MarketBar, bar_type: object):
    """Convert a source value to a signal-only Equity Bar.

    The Equity's dedicated SIGNAL venue is deliberately separate from every
    execution venue. The factor runtime consumes this ID; family strategies
    receive only physical contract IDs from ExecutionRouteRef.
    """
    if (bar.signal_product_ref or bar.continuous_product) is None:
        raise ValueError("signal Bar must retain its source product identity")
    if bar.volume != bar.volume.to_integral_value():
        raise ValueError("futures signal volume must be integral contract count")
    from nautilus_trader.model import Bar, Price, Quantity

    def price(value: Decimal):
        formatted = f"{value:.9f}"
        if Decimal(formatted) != value:
            raise ValueError("signal price exceeds frozen 9-decimal precision")
        return Price.from_str(formatted)

    return Bar(
        bar_type=bar_type, open=price(bar.open), high=price(bar.high),
        low=price(bar.low), close=price(bar.close),
        volume=Quantity.from_str(str(int(bar.volume))),
        ts_event=bar.clock.interval_end_ns,
        # Move the signal publication one nanosecond past the same-minute
        # physical Bar event, whose open is already in the past at this point.
        ts_init=bar.clock.available_at_ns + SIGNAL_PUBLICATION_DELAY_NS,
    )


def _assert_signal_readback(catalog, bar_type, source_bars: list[MarketBar]) -> None:
    read = catalog.query_bars(
        identifiers=[str(bar_type)],
        start=source_bars[0].clock.available_at_ns,
        # Include the final Bar's one-nanosecond-later publication timestamp.
        end=source_bars[-1].clock.available_at_ns + SIGNAL_PUBLICATION_DELAY_NS,
    )
    if len(read) != len(source_bars):
        raise ValueError(f"signal catalog readback count {len(read)} != {len(source_bars)}")
    for expected, actual in zip(source_bars, read, strict=True):
        if (actual.ts_event != expected.clock.interval_end_ns
                or actual.ts_init != expected.clock.available_at_ns + SIGNAL_PUBLICATION_DELAY_NS):
            raise ValueError("signal catalog readback clock mismatch")
        for name in ("open", "high", "low", "close", "volume"):
            if Decimal(str(getattr(actual, name))) != getattr(expected, name):
                raise ValueError(f"signal catalog readback {name} mismatch")


def _signal_source_instrument_id(contract_uid: str, instrument_code: str) -> str:
    """Bind a source contract code to the venue frozen in its UID."""
    parts = str(contract_uid).split("|")
    if len(parts) != 4 or parts[1] != "F":
        raise ValueError("continuous signal route is not a listed futures contract")
    code = str(instrument_code).strip()
    if "." in code:
        symbol, declared_venue = code.rsplit(".", 1)
        if declared_venue != parts[0]:
            raise ValueError("signal contract code venue differs from its contract UID")
    else:
        symbol = code
    if not symbol or any(character in symbol for character in "|@ "):
        raise ValueError("signal contract code is not a Nautilus symbol")
    return f"{symbol}.{parts[0]}"


@batch_input_budget
def stage_signal_minute_catalog_group(
    source_path: str | Path,
    requests: tuple[SignalCatalogWriteRequest, ...],
    bar_rows: Iterator[tuple[MarketBar, ...]], *,
    max_bars: int = 100_000,
    max_total_bars: int | None = None,
    batch_bars: int = 4_096,
) -> tuple[SignalCatalogReceipt, ...]:
    """Stage several signal bases from one file scan with bounded fan-out.

    Each input tuple contains one Bar per request for a single source row.
    Memory is bounded by ``len(requests) * batch_bars``; no full series is
    retained, and all sibling catalogs publish only after every readback passes.
    """
    from nautilus_trader import __version__ as nt_version
    from nautilus_trader.model import (
        BarType, Currency, Equity, InstrumentId, Price, Quantity, Symbol, Venue,
    )
    from nautilus_trader.persistence import ParquetDataCatalog
    from server.services.nautilus_bridge.session_calendar import TradingSessionSummary

    if not requests or len(requests) > 6:
        raise ValueError("signal catalog group must contain 1..6 series")
    if max_bars < 1 or batch_bars < 1 or batch_bars > 4_096:
        raise ValueError("signal Bar or batch budget is invalid")
    if max_total_bars is not None and max_total_bars < 1:
        raise ValueError("total signal Bar budget must be positive")
    if nt_version != NAUTILUS_VERSION:
        raise RuntimeError(f"NautilusTrader pin mismatch: {nt_version}")

    source = Path(source_path).resolve(strict=True)
    if source.is_dir():
        raise ValueError("signal source must be one Parquet file")
    normalized = []
    seen_targets: set[Path] = set()
    seen_refs: set[str] = set()
    for request in requests:
        if not isinstance(request, SignalCatalogWriteRequest):
            raise TypeError("signal catalog group contains an invalid write request")
        if not request.signal_product_ref or not request.series_ref or not request.price_basis:
            raise ValueError("signal product, series and price basis are required")
        if not isinstance(request.adjustment_policy, ContinuousAdjustmentPolicy):
            raise TypeError("signal adjustment policy must be typed")
        target = Path(request.target_dir).resolve()
        if target in seen_targets or request.signal_product_ref in seen_refs:
            raise ValueError("signal catalog group contains duplicate identity or target")
        if target.exists():
            raise FileExistsError(target)
        if not target.parent.is_dir():
            raise FileNotFoundError(target.parent)
        seen_targets.add(target)
        seen_refs.add(request.signal_product_ref)
        normalized.append((request, target))

    initial_stat = source.stat()
    source_hash = _sha256_file(source)
    started = time.perf_counter()
    sinks: list[dict[str, object]] = []
    published: list[Path] = []
    try:
        for request, target in normalized:
            staged = Path(tempfile.mkdtemp(
                prefix=f".{target.name}-staging-", dir=target.parent,
            ))
            sink = {
                "request": request, "target": target, "staged": staged,
                "catalog": None, "selected_hash": hashlib.sha256(),
                "selected_clock": hashlib.sha256(), "selected_count": 0,
                "first": None, "last": None, "previous_uid": None,
                "routes": [], "session_summary": TradingSessionSummary(),
                "batch": [], "instrument": None, "bar_type": None,
                "previous_instrument_code": None,
            }
            sinks.append(sink)
            sink["catalog"] = ParquetDataCatalog(str(staged))

        def flush(sink: dict[str, object]) -> None:
            batch = sink["batch"]
            if not batch:
                return
            bar_type = sink["bar_type"]
            if bar_type is None:
                raise ValueError("signal Bar type was not initialized")
            catalog = sink["catalog"]
            catalog.write_bars([
                _to_nautilus_signal_bar(item, bar_type) for item in batch
            ])
            _assert_signal_readback(catalog, bar_type, batch)
            batch.clear()

        total_count = 0
        for row in bar_rows:
            if not isinstance(row, tuple) or len(row) != len(sinks):
                raise ValueError("shared signal scan row does not match its output group")
            for sink, bar in zip(sinks, row, strict=True):
                request = sink["request"]
                if (not isinstance(bar, MarketBar)
                        or (bar.signal_product_ref or bar.continuous_product) != request.series_ref
                        or Path(bar.source_path).resolve() != source):
                    raise TypeError("signal group Bar lost its exact series or source identity")
                selected_count = int(sink["selected_count"]) + 1
                if selected_count > max_bars:
                    raise ValueError("signal catalog exceeds explicit Bar budget")
                total_count += 1
                if max_total_bars is not None and total_count > max_total_bars:
                    raise ValueError("signal catalogs exceed the total Bar budget")
                instrument = sink["instrument"]
                if instrument is None:
                    parts = str(bar.contract_uid).split("|")
                    if len(parts) != 4 or parts[1] != "F":
                        raise ValueError("signal route does not name a listed futures contract")
                    instrument_symbol = "SIG" + hashlib.sha256(
                        request.signal_product_ref.encode("utf-8")
                    ).hexdigest()[:18].upper()
                    symbol = Symbol(instrument_symbol)
                    instrument = Equity(
                        instrument_id=InstrumentId(symbol, Venue(parts[0])),
                        raw_symbol=symbol, currency=Currency.from_str("CNY"),
                        price_precision=9, price_increment=Price.from_str("0.000000001"),
                        lot_size=Quantity.from_int(1), ts_event=0, ts_init=0,
                        info={"factor_tester_role": ("raw_contract_signal" if bar.signal_product_ref else "continuous_signal"),
                              "execution_allowed": False},
                    )
                    bar_type = BarType.from_str(
                        f"{instrument.id}-1-MINUTE-LAST-EXTERNAL"
                    )
                    sink["catalog"].write_instruments([instrument])
                    sink["instrument"] = instrument
                    sink["bar_type"] = bar_type
                elif str(bar.contract_uid).split("|", 1)[0] != str(instrument.id.venue):
                    raise ValueError(
                        "continuous series changes exchange across its frozen signal window"
                    )
                if sink["previous_uid"] != bar.contract_uid:
                    proof = (
                        f"{source_hash}|{bar.contract_uid}|"
                        f"{bar.clock.interval_end_ns}|{bar.clock.available_at_ns}"
                    ).encode("utf-8")
                    route = {
                        "contract_uid": bar.contract_uid,
                        "trading_day": bar.trading_day.isoformat(),
                        "instrument_id": _signal_source_instrument_id(
                            bar.contract_uid, bar.instrument_code,
                        ),
                        "effective_at_ns": bar.clock.interval_open_ns,
                        "observed_at_ns": bar.clock.available_at_ns + SIGNAL_PUBLICATION_DELAY_NS,
                        "mapping_ref": "first-bar:" + hashlib.sha256(proof).hexdigest(),
                        "availability_basis": "first_bar_observation",
                    }
                    previous_uid = sink["previous_uid"]
                    previous_code = sink["previous_instrument_code"]
                    if previous_uid and previous_code:
                        route.update({
                            "pre_contract_uid": previous_uid,
                            "post_contract_uid": bar.contract_uid,
                            "pre_instrument_id": _signal_source_instrument_id(
                                previous_uid, str(previous_code),
                            ),
                            "post_instrument_id": _signal_source_instrument_id(
                                bar.contract_uid, bar.instrument_code,
                            ),
                        })
                    sink["routes"].append(route)
                    sink["previous_uid"] = bar.contract_uid
                    sink["previous_instrument_code"] = bar.instrument_code
                sink["selected_hash"].update(_bar_digest_line(bar))
                sink["selected_clock"].update(
                    int(bar.clock.interval_end_ns).to_bytes(8, "big", signed=True)
                )
                sink["session_summary"].add(
                    bar.trading_day, bar.clock.interval_open_ns,
                    bar.clock.interval_end_ns,
                )
                if sink["first"] is None:
                    sink["first"] = bar
                sink["last"] = bar
                sink["selected_count"] = selected_count
                sink["batch"].append(bar)
                if len(sink["batch"]) == batch_bars:
                    flush(sink)

        for sink in sinks:
            flush(sink)
            if (sink["first"] is None or sink["last"] is None
                    or sink["instrument"] is None or sink["bar_type"] is None):
                raise ValueError("source contains no continuous signal bars in selected window")

        final_stat = source.stat()
        if (initial_stat.st_size, initial_stat.st_mtime_ns) != (
            final_stat.st_size, final_stat.st_mtime_ns
        ):
            raise RuntimeError("signal source changed while catalogs were staged")

        import pyarrow.parquet as pq
        receipts = []
        for sink in sinks:
            request = sink["request"]
            staged = sink["staged"]
            instrument = sink["instrument"]
            bar_type = sink["bar_type"]
            first, last = sink["first"], sink["last"]
            files = tuple({
                "path": file.relative_to(staged).as_posix(),
                "bytes": file.stat().st_size,
                "sha256": _sha256_file(file),
                "type_name": (pq.read_schema(file).metadata or {})
                    .get(b"type_name", b"").decode(),
            } for file in sorted(staged.rglob("*.parquet")))
            receipt = SignalCatalogReceipt(
                schema_version=2, engine=f"NautilusTrader {nt_version}",
                instrument_id=str(instrument.id),
                signal_product_ref=request.signal_product_ref,
                series_ref=request.series_ref, price_basis=request.price_basis,
                bar_type=str(bar_type), source_path=str(source),
                source_bytes=initial_stat.st_size, source_mtime_ns=initial_stat.st_mtime_ns,
                source_sha256=source_hash, selected_count=int(sink["selected_count"]),
                first_event_ns=first.clock.interval_end_ns,
                last_event_ns=last.clock.interval_end_ns,
                first_available_ns=first.clock.available_at_ns + SIGNAL_PUBLICATION_DELAY_NS,
                last_available_ns=last.clock.available_at_ns + SIGNAL_PUBLICATION_DELAY_NS,
                last_source_available_ns=last.clock.available_at_ns,
                selected_bars_sha256=sink["selected_hash"].hexdigest(),
                catalog_files=files, route_observations=tuple(sink["routes"]),
                elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
                process_peak_rss_bytes=_peak_rss_bytes(), max_batch_bars=batch_bars,
                bundle_id=request.bundle_id, bundle_version=request.bundle_version,
                bundle_fingerprint=request.bundle_fingerprint, member_id=request.member_id,
                source_ordinal_start=first.row_number - 1,
                selected_clock_sha256=sink["selected_clock"].hexdigest(),
                source_manager_id=request.source_manager_id,
                source_node_id=request.source_node_id,
                source_installation_ref=request.source_installation_ref,
                source_product_ref=request.source_product_ref,
                adjustment_policy=request.adjustment_policy,
                session_summaries=tuple({
                    "trading_day": item.trading_day.isoformat(),
                    "start_ns": item.start_ns, "end_ns": item.end_ns,
                    "bar_count": item.bar_count,
                } for item in sink["session_summary"].sessions()),
            )
            (staged / "factor_tester_signal_catalog_receipt.json").write_text(
                json.dumps(asdict(receipt), ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                encoding="utf-8",
            )
            receipts.append(receipt)

        for sink in sinks:
            os.replace(sink["staged"], sink["target"])
            published.append(sink["target"])
        return tuple(receipts)
    except Exception:
        for sink in sinks:
            staged = sink.get("staged")
            if isinstance(staged, Path):
                shutil.rmtree(staged, ignore_errors=True)
        for target in published:
            shutil.rmtree(target, ignore_errors=True)
        raise


def stage_signal_minute_catalog(
    source_path: str | Path, target_dir: str | Path, *,
    signal_product_ref: str, series_ref: str, price_basis: str,
    bars: Iterator[MarketBar], max_bars: int = 100_000,
    batch_bars: int = 4_096, bundle_id: str = "", bundle_version: str = "",
    bundle_fingerprint: str = "", member_id: str = "",
    source_manager_id: str = "", source_node_id: str = "",
    source_installation_ref: str = "", source_product_ref: str = "",
    adjustment_policy: ContinuousAdjustmentPolicy | None = None,
) -> SignalCatalogReceipt:
    """Compatibility wrapper for staging one continuous signal catalog."""
    request = SignalCatalogWriteRequest(
        target_dir=Path(target_dir), signal_product_ref=signal_product_ref,
        series_ref=series_ref, price_basis=price_basis,
        bundle_id=bundle_id, bundle_version=bundle_version,
        bundle_fingerprint=bundle_fingerprint, member_id=member_id,
        source_manager_id=source_manager_id, source_node_id=source_node_id,
        source_installation_ref=source_installation_ref,
        source_product_ref=source_product_ref,
        adjustment_policy=(adjustment_policy or ContinuousAdjustmentPolicy.default()),
    )
    rows = ((bar,) for bar in bars)
    return stage_signal_minute_catalog_group(
        source_path, (request,), rows, max_bars=max_bars,
        max_total_bars=max_bars, batch_bars=batch_bars,
    )[0]


def stage_contract_daily_catalog(
    source_path: str | Path, target_dir: str | Path, *,
    contract_uid: str, instrument_spec: FuturesContractSpec,
    start_ns: int, end_ns: int, product_codes: set[str],
    session_for_day: Callable, source_time_unit: str = "validated",
    batch_bars: int = 4_096, max_bars: int = 100_000,
    bundle_id: str = "", bundle_version: str = "",
    bundle_fingerprint: str = "", member_id: str = "",
    source_manager_id: str = "", source_node_id: str = "",
    source_installation_ref: str = "",
    settlement_input: SettlementCatalogInput | None = None,
) -> CatalogReceipt:
    """Write one contract's date-labelled DAY1 bars in bounded NT batches.

    The source label is never the event time; ``session_for_day`` supplies the
    source-owned exchange calendar used by ``daily_clock``.
    """
    return _stage_contract_catalog(
        source_path, target_dir, contract_uid=contract_uid,
        instrument_spec=instrument_spec, start_ns=start_ns, end_ns=end_ns,
        bars=iter_daily_bars(
            Path(source_path), product_codes=product_codes,
            session_for_day=session_for_day, raw_unit=source_time_unit,
            batch_size=batch_bars, start_ns=start_ns, end_ns=end_ns,
            contract_uids={contract_uid},
        ),
        bar_type_suffix="1-DAY-LAST-EXTERNAL",
        batch_bars=batch_bars, max_bars=max_bars,
        bundle_id=bundle_id, bundle_version=bundle_version,
        bundle_fingerprint=bundle_fingerprint, member_id=member_id,
        source_manager_id=source_manager_id, source_node_id=source_node_id,
        source_installation_ref=source_installation_ref,
        settlement_input=settlement_input,
    )
