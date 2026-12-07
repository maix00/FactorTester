"""Validate frozen catalogs and feed bounded replay batches to Nautilus."""

from __future__ import annotations

import hashlib
import json
import os
import resource
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from server.services.nautilus_bridge.catalog import (
    catalog_settlement_stream_manifest,
    validate_catalog_settlement_records,
)
from server.services.nautilus_bridge.catalog_identity import verify_catalog_receipt_identity
from server.services.nautilus_bridge.version import NAUTILUS_VERSION
from traderesearch_data.nautilus import CatalogMemberRef, SignalCatalogRef

MINUTE_NS = 60_000_000_000


def _rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value * (1024 if sys.platform.startswith("linux") else 1))


@dataclass(frozen=True, slots=True)
class ReplayInput:
    catalog_dir: Path
    expected_contract_uid: str
    frozen_ref: CatalogMemberRef | None = None


@dataclass(frozen=True, slots=True)
class SignalReplayInput:
    catalog_dir: Path
    expected_product_ref: str
    frozen_ref: SignalCatalogRef | None = None


def _verify_catalog_files(folder: Path, receipt: dict) -> None:
    """Verify the exact Parquet inventory before the native directory scan."""
    files = receipt.get("catalog_files")
    if not isinstance(files, (list, tuple)) or not files:
        raise ValueError("catalog receipt requires a frozen Parquet inventory")
    inventory: dict[str, dict] = {}
    for item in files:
        relative = Path(item["path"])
        if (relative.is_absolute() or ".." in relative.parts
                or relative.suffix != ".parquet" or relative.as_posix() != item["path"]):
            raise ValueError("invalid catalog receipt Parquet path")
        if item["path"] in inventory:
            raise ValueError("duplicate Parquet path in catalog receipt")
        inventory[item["path"]] = item

    published = set()
    for directory, _subdirectories, filenames in folder.walk():
        for name in filenames:
            path = directory / name
            if path.is_symlink():
                raise ValueError("catalog inventory contains a symbolic link")
            if path.suffix == ".parquet":
                published.add(path.relative_to(folder).as_posix())
    if published != inventory.keys():
        raise ValueError("catalog Parquet inventory differs from frozen receipt")

    for relative, item in inventory.items():
        path = folder / relative
        with path.open("rb") as source:
            if os.fstat(source.fileno()).st_size != item["bytes"]:
                raise ValueError("catalog bytes differ from frozen receipt")
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if digest != item["sha256"]:
            raise ValueError("catalog hash differs from frozen receipt")


def _load_input(item: ReplayInput | SignalReplayInput):
    from nautilus_trader.persistence import ParquetDataCatalog

    folder = Path(item.catalog_dir).resolve(strict=True)
    is_signal = isinstance(item, SignalReplayInput)
    receipt_name = (
        "factor_tester_signal_catalog_receipt.json" if is_signal
        else "factor_tester_catalog_receipt.json"
    )
    receipt_path = folder / receipt_name
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if receipt.get("engine") != f"NautilusTrader {NAUTILUS_VERSION}":
        raise ValueError("catalog was not staged with pinned NautilusTrader")
    if is_signal:
        if receipt.get("signal_product_ref") != item.expected_product_ref:
            raise ValueError("signal catalog does not match the requested product identity")
        price_basis = receipt.get("price_basis")
        if price_basis not in {
            "raw", "causal_back_adjusted", "front_adjusted_future_dependent",
        }:
            raise ValueError("backtest signal must use a declared continuous series")
        if receipt.get("schema_version", 1) >= 2:
            from traderesearch_data.nautilus import ContinuousAdjustmentPolicy

            expected_adjustment = {
                "raw": ContinuousAdjustmentPolicy.raw(),
                "causal_back_adjusted": ContinuousAdjustmentPolicy.causal(),
                "front_adjusted_future_dependent": ContinuousAdjustmentPolicy.default(),
            }[price_basis]
            if receipt.get("adjustment_policy") != expected_adjustment.manifest():
                raise ValueError(
                    "signal adjustment metadata differs from its declared series"
                )
        if (type(receipt.get("source_ordinal_start")) is not int
                or not re.fullmatch(
                    r"[0-9a-f]{64}", str(receipt.get("selected_clock_sha256") or "")
                )):
            raise ValueError("signal catalog is missing its source clock receipt")
    else:
        if receipt.get("contract_uid") != item.expected_contract_uid:
            raise ValueError("catalog contract UID does not match the requested identity")
        if "|F|" not in str(item.expected_contract_uid):
            raise ValueError("replay accepts futures contracts only")
    if item.frozen_ref is not None:
        verify_catalog_receipt_identity(receipt, item.frozen_ref)
    _verify_catalog_files(folder, receipt)
    catalog = ParquetDataCatalog(str(folder))
    instruments = catalog.instruments(instrument_ids=[receipt["instrument_id"]])
    if len(instruments) != 1 or str(instruments[0].id) != receipt["instrument_id"]:
        raise ValueError("catalog instrument identity differs from its receipt")
    return folder, catalog, receipt, instruments[0]


def preflight_catalogs(opened, *, max_input_bars: int) -> tuple[int, int, int]:
    """Check frozen row counts before any Bar query or engine allocation.

    Counts belong to the hash-verified receipts, not a caller's estimate.
    Query boundaries use ts_init, as does Nautilus' Parquet catalog.
    """
    if isinstance(max_input_bars, bool) or not isinstance(max_input_bars, int) or max_input_bars <= 0:
        raise ValueError("replay bar cap must be a positive integer")
    first = last = None
    total = 0
    for _folder, _catalog, receipt, _instrument in opened:
        count = receipt.get("selected_count")
        if type(count) is not int or count <= 0:
            raise ValueError("catalog receipt needs a positive frozen row count")
        start = receipt.get("first_available_ns")
        end = receipt.get("last_available_ns")
        if type(start) is not int or type(end) is not int or not 0 <= start <= end:
            raise ValueError("catalog receipt has an invalid replay range")
        total += count
        if total > max_input_bars:
            raise ValueError("catalog receipts exceed the explicit replay bar cap")
        first = start if first is None else min(first, start)
        last = end if last is None else max(last, end)
    if first is None:
        raise ValueError("replay needs at least one catalog")
    return first, last, total


from traderesearch_data.shared_cache import batch_input_budget


def _trading_end_catalogs(rows):
    """Verify one native final-session closure against each physical receipt."""
    from nautilus_trader.model import MarketStatusAction, NautilusDataType
    import pyarrow.parquet as pq

    for folder, catalog, receipt, instrument in rows:
        close_ns = receipt.get("trading_end_ns")
        files = [
            folder / item["path"] for item in receipt.get("catalog_files", ())
            if item.get("type_name") == "InstrumentStatus"
        ]
        if close_ns is None and not files:
            continue
        if (type(close_ns) is not int or close_ns < receipt["last_available_ns"]
                or instrument is None or not files
                or sum(pq.read_metadata(path).num_rows for path in files) != 1):
            raise ValueError("invalid frozen final trading session")
        events = catalog.query(NautilusDataType.InstrumentStatus, files=[str(path) for path in files])
        if len(events) != 1:
            raise ValueError("missing frozen final trading session event")
        event, = events
        if (event.instrument_id != instrument.id or event.action != MarketStatusAction.CLOSE
                or event.ts_event != close_ns or event.ts_init != close_ns
                or event.is_trading is not False or event.is_quoting is not False):
            raise ValueError("native closure differs from the frozen trading session")
        yield {
            "type_name": "InstrumentStatus", "root": folder, "receipt": receipt,
            "instrument_id": str(instrument.id), "count": 1,
            "first_available_ns": close_ns, "last_available_ns": close_ns,
        }


@batch_input_budget
def replay_catalog_batches(engine, opened, *, max_input_bars: int, batch_minutes: int = 20,
                           max_batch_bars: int = 250_000,
                           query_memory_limit_bytes: int = 128 * 1024 * 1024,
                           input_transport: str = "catalog",
                           additional_catalogs=(),
                           daily_settlement_instrument_ids: tuple[str, ...] = (),
                           check_cancelled=None):
    """Use Nautilus' native Catalog merge/replay on the configured engine.

    Only frozen receipt validation/configuration crosses Python here. Market
    batches never enter a Python merge, list conversion or add_data loop.
    """
    if isinstance(batch_minutes, bool) or not isinstance(batch_minutes, int) or batch_minutes <= 0:
        raise ValueError("batch_minutes must be a positive integer")
    if input_transport not in {"catalog", "shared"}:
        raise ValueError("unknown input transport")
    rows = tuple(opened)
    if isinstance(daily_settlement_instrument_ids, (str, bytes)):
        raise TypeError("daily settlement instrument IDs must be a collection")
    settlement_instruments = frozenset(daily_settlement_instrument_ids)
    if any(not isinstance(value, str) or not value for value in settlement_instruments):
        raise ValueError("daily settlement instrument IDs must be nonempty strings")
    first, last, expected = preflight_catalogs(rows, max_input_bars=max_input_bars)
    final_sessions = tuple(_trading_end_catalogs(rows))
    additional_catalogs = (*additional_catalogs, *final_sessions)
    instrument_catalogs = tuple(item for item in additional_catalogs if item["type_name"] == "FuturesContract")
    trailing_catalogs = tuple(item for item in additional_catalogs if item["type_name"] != "FuturesContract")
    # Custom factor streams require the shared merge. Native closes work with
    # both replay transports.
    if any(item["type_name"] not in {"InstrumentClose", "InstrumentStatus"} for item in trailing_catalogs):
        input_transport = "shared"
    additional_count = sum(int(item["count"]) for item in additional_catalogs)
    if any(int(item["count"]) <= 0 for item in additional_catalogs):
        raise ValueError("additional catalog event counts must be positive")
    if additional_catalogs:
        first = min(first, *(int(item["first_available_ns"]) for item in additional_catalogs))
        last = max(last, *(int(item["last_available_ns"]) for item in additional_catalogs))
    # Nautilus' catalog iterator treats query endpoints as exclusive. Widen by
    # one nanosecond so the hash-verified first and last receipt rows survive.
    query_start = max(0, first - 1)
    query_end = last + 1
    if isinstance(max_batch_bars, bool) or not isinstance(max_batch_bars, int) or max_batch_bars < 1:
        raise ValueError("max_batch_bars must be a positive integer")
    if (isinstance(query_memory_limit_bytes, bool) or not isinstance(query_memory_limit_bytes, int)
            or query_memory_limit_bytes < 1):
        raise ValueError("query memory limit must be a positive integer")
    from nautilus_trader.config import BacktestDataConfig
    from nautilus_trader.model import InstrumentId, NautilusDataType
    data = [BacktestDataConfig(
        data_type=NautilusDataType.Bar, catalog_path=str(folder),
        bar_types=[str(receipt["bar_type"])],
        # One streaming table per homogeneous catalog directory. The native
        # default opens one buffered query per file, multiplying prefetch/RSS.
        optimize_file_loading=True,
        start_time=max(0, int(receipt["first_available_ns"]) - 1),
        end_time=int(receipt["last_available_ns"]) + 1,
    ) for folder, _catalog, receipt, _instrument in rows]
    from .settlement import verify_catalog_settlement_events

    settlement_count = 0
    settlement_rows = []
    scheduled_settlements: set[str] = set()
    for folder, _catalog, receipt, instrument in rows:
        # InstrumentClose(DailySettlement) changes Nautilus account and
        # position state. Catalog presence alone must never enable accounting.
        instrument_id = str(instrument.id) if instrument is not None else None
        if instrument_id not in settlement_instruments:
            continue
        records = validate_catalog_settlement_records(receipt)
        if not records or not catalog_settlement_stream_manifest(receipt, records):
            raise ValueError(f"{instrument_id} has no frozen official settlement input")
        if instrument_id in scheduled_settlements:
            raise ValueError(f"multiple settlement streams for {instrument_id}")
        verify_catalog_settlement_events(folder, _catalog, receipt, records)
        scheduled_settlements.add(instrument_id)
        start = max(0, int(records[0]["event_ns"]) - 1)
        end = int(records[-1]["event_ns"]) + 1
        query_start = min(query_start, start)
        query_end = max(query_end, end)
        settlement_count += len(records)
        settlement_rows.append((folder, _catalog, receipt, instrument))
        data.append(BacktestDataConfig(
            data_type=NautilusDataType.InstrumentClose, catalog_path=str(folder),
            instrument_id=InstrumentId.from_str(str(instrument.id)),
            optimize_file_loading=True,
            start_time=start,
            end_time=end,
        ))
    missing = settlement_instruments - scheduled_settlements
    if missing:
        raise ValueError("enabled instruments missing a frozen settlement stream: " + ", ".join(sorted(missing)))
    if input_transport == "catalog":
        data[:0] = [BacktestDataConfig(
            data_type=NautilusDataType.Instrument, catalog_path=str(item["root"]),
            instrument_id=InstrumentId.from_str(item["instrument_id"]),
            optimize_file_loading=True,
            start_time=max(0, int(item["first_available_ns"]) - 1),
            end_time=int(item["last_available_ns"]) + 1,
        ) for item in instrument_catalogs]
        data.extend(BacktestDataConfig(
            data_type=getattr(NautilusDataType, item["type_name"]), catalog_path=str(item["root"]),
            instrument_id=InstrumentId.from_str(item["instrument_id"]),
            optimize_file_loading=True,
            start_time=max(0, int(item["first_available_ns"]) - 1),
            end_time=int(item["last_available_ns"]) + 1,
        ) for item in trailing_catalogs)
    chunk_size = min(batch_minutes * len(rows), max_batch_bars, 1_000_000)
    if input_transport == "shared":
        from .shared_inputs import replay_shared_catalogs
        total, batches, largest, source_counts = replay_shared_catalogs(engine, rows,
            chunk_size=chunk_size, max_chunk_events=max_batch_bars,
            max_input_events=expected + settlement_count + additional_count,
            start=query_start, end=query_end,
            query_memory_limit_bytes=query_memory_limit_bytes,
            instrument_catalogs=instrument_catalogs, additional_catalogs=trailing_catalogs,
            settlement_rows=settlement_rows,
            check_cancelled=check_cancelled)
    else:
        memory_per_stream = query_memory_limit_bytes // len(data)
        if memory_per_stream == 0:
            raise ValueError("query memory budget is smaller than the native stream count")
        total, batches, largest, source_counts = engine.run_catalogs(
            data=data, chunk_size=chunk_size,
            max_chunk_events=max_batch_bars, start=query_start, end=query_end,
            query_memory_limit_bytes=memory_per_stream,
        )
    if total < settlement_count:
        raise ValueError("native replay total is smaller than settlement events")
    if total < settlement_count + additional_count:
        raise ValueError("native replay total is smaller than additional catalog inputs")
    total -= settlement_count + additional_count
    expected_source_counts = [int(item["count"]) for item in instrument_catalogs]
    expected_source_counts.extend(int(row[2]["selected_count"]) for row in rows)
    expected_source_counts.extend(len(row[2]["settlement_records"])
        for row in settlement_rows)
    expected_source_counts.extend(int(item["count"]) for item in trailing_catalogs)
    if list(source_counts) != expected_source_counts:
        raise ValueError(
            "native per-source replay counts differ from frozen receipts: "
            f"actual={list(source_counts)!r}, expected={expected_source_counts!r}"
        )
    if total != expected or engine.iteration != expected + settlement_count + additional_count:
        raise ValueError("native catalog replay count differs from the frozen receipts")
    source_inputs = tuple({
        "bundle_id": str(receipt.get("bundle_id") or ""),
        "bundle_version": str(receipt.get("bundle_version") or ""),
        "bundle_fingerprint": str(receipt.get("bundle_fingerprint") or ""),
        "member_id": str(receipt.get("member_id") or ""),
        "contract_uid": str(receipt.get("contract_uid") or ""),
        "signal_product_ref": str(receipt.get("signal_product_ref") or ""),
        "series_ref": str(receipt.get("series_ref") or ""),
        "price_basis": str(receipt.get("price_basis") or ""),
        "source_sha256": str(receipt.get("source_sha256") or ""),
    } for _folder, _catalog, receipt, _instrument in rows)
    return {"bars": total, "settlements": settlement_count,
            "input_transport": input_transport,
            "additional_events": additional_count,
            **({"final_trading_sessions": tuple({
                "contract_uid": item["receipt"]["contract_uid"],
                "instrument_id": item["instrument_id"],
                "trading_end_ns": item["last_available_ns"],
            } for item in final_sessions)} if final_sessions else {}),
            "additional_inputs": tuple({
                "type_name": str(item["type_name"]),
                "count": int(item["count"]),
                "first_available_ns": int(item["first_available_ns"]),
                "last_available_ns": int(item["last_available_ns"]),
                "product_refs": tuple(map(str, item.get("product_refs", ()))),
                "columns": tuple(map(str, item.get("columns", ()))),
                "identity": dict(item.get("identity") or {}),
            } for item in additional_catalogs),
            "source_inputs": source_inputs,
            "process_peak_rss_bytes": _rss_bytes(),
            "batch_count": batches, "max_batch_bars": largest}
