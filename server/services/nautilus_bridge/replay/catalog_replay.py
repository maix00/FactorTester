"""Bounded local NautilusTrader replay of already frozen T/TL catalogs.

This is an isolated validation entry point, not a Job submission API or a
claim that a paper factor has been reproduced.  The only optional orders are
an explicitly synthetic engine probe.  Fees/margin in a probe are test inputs.
"""

from __future__ import annotations

import hashlib
import json
import os
import resource
import re
import sys
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from server.services.nautilus_bridge.catalog import validate_catalog_settlement_records
from server.services.nautilus_bridge.reports import export_backtest_reports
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


@dataclass(frozen=True, slots=True)
class ReplayReceipt:
    schema_version: int
    engine: str
    mode: Literal["market_only", "synthetic_order_probe"]
    factor_claim: str
    input_receipts: tuple[str, ...]
    instrument_ids: tuple[str, ...]
    input_bars: int
    next_bar_open_orders: int
    first_event_ns: int
    last_event_ns: int
    position_cost_basis: str
    position_cost_basis_by_instrument: dict[str, str]
    batch_count: int
    max_batch_bars: int
    max_batch_events: int
    elapsed_ms: float
    process_peak_rss_bytes: int
    native_iterations: int
    native_orders: int
    native_positions: int
    native_settlements: int
    source_inputs: tuple[dict[str, str], ...]
    probe_fill_prices: tuple[str, ...]
    execution_assumptions: tuple[str, ...]
    reports: dict[str, object]


def catalog_receipt_identity(ref: CatalogMemberRef | SignalCatalogRef) -> dict[str, object]:
    identity = {"bundle_id": ref.bundle_id, "member_id": ref.member_id, "bar_type": ref.bar_type}
    if ref.source_revision is not None:
        identity["source_sha256"] = ref.source_revision
    identity.update({
        field: value for field in (
            "bundle_version", "bundle_fingerprint", "source_manager_id",
            "source_node_id", "source_installation_ref",
        ) if (value := getattr(ref, field))
    })
    if isinstance(ref, SignalCatalogRef):
        identity.update({
            "signal_product_ref": ref.product_ref,
            "series_ref": ref.series_ref,
            "instrument_id": ref.instrument_id,
            "price_basis": ref.price_basis,
        })
        if ref.source_installation_ref:
            identity["source_product_ref"] = ref.source_product_ref
    else:
        identity["contract_uid"] = ref.contract_uid
    return identity


def verify_catalog_receipt_identity(receipt: dict, ref: CatalogMemberRef | SignalCatalogRef) -> None:
    for field, expected in catalog_receipt_identity(ref).items():
        if receipt.get(field) != expected:
            raise ValueError(f"catalog receipt {field} differs from its frozen source reference")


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
    rows = tuple(opened)
    if not rows:
        raise ValueError("replay needs at least one catalog")
    counts = [int(row[2]["selected_count"]) for row in rows]
    if any(count <= 0 for count in counts):
        raise ValueError("catalog receipt needs a positive frozen row count")
    total = sum(counts)
    if total > max_input_bars:
        raise ValueError("catalog receipts exceed the explicit replay bar cap")
    first = min(int(row[2]["first_available_ns"]) for row in rows)
    last = max(int(row[2]["last_available_ns"]) for row in rows)
    if first < 0 or last < first:
        raise ValueError("catalog receipt has an invalid replay range")
    return first, last, total


from traderesearch_data.shared_cache import batch_input_budget


@batch_input_budget
def replay_catalog_batches(engine, opened, *, max_input_bars: int, batch_minutes: int = 20,
                           max_batch_bars: int = 250_000,
                           query_memory_limit_bytes: int = 128 * 1024 * 1024,
                           input_transport: str = "catalog",
                           additional_catalogs=(),
                           daily_settlement_instrument_ids: tuple[str, ...] = ()):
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
    additional_catalogs = tuple(additional_catalogs)
    # BacktestDataConfig currently enumerates market streams. Custom factor
    # inputs use Nautilus Data batches through the same native merge loop.
    if additional_catalogs:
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
        if not records:
            continue
        if instrument_id in scheduled_settlements:
            raise ValueError(f"multiple settlement streams for {instrument_id}")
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
    chunk_size = min(batch_minutes * len(rows), max_batch_bars, 1_000_000)
    if input_transport == "shared":
        from .shared_inputs import replay_shared_catalogs
        total, batches, largest, source_counts = replay_shared_catalogs(engine, rows,
            chunk_size=chunk_size, max_chunk_events=max_batch_bars,
            max_input_events=expected + settlement_count + additional_count,
            start=query_start, end=query_end,
            query_memory_limit_bytes=query_memory_limit_bytes,
            additional_catalogs=additional_catalogs, settlement_rows=settlement_rows)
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
    expected_source_counts = [int(row[2]["selected_count"]) for row in rows]
    expected_source_counts.extend(len(row[2]["settlement_records"])
        for row in settlement_rows)
    expected_source_counts.extend(int(item["count"]) for item in additional_catalogs)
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


def run_small_catalog_replay(
    inputs: tuple[ReplayInput, ...], output_dir: Path, *,
    max_input_bars: int = 2_000, batch_minutes: int = 20,
    max_batch_bars: int = 250_000,
    max_replay_days: int = 2,
    synthetic_order_probe: bool = False,
    daily_settlement_instrument_ids: tuple[str, ...] = (),
    frozen_factor_ref: str | None = None,
    position_cost_basis: str = "WEIGHTED_AVERAGE",
    position_cost_basis_by_instrument: Mapping[str, str] | None = None,
    write_replay_receipt: bool = True,
    report_outputs: frozenset[str] = frozenset(),
) -> ReplayReceipt:
    """Replay a tiny, receipt-checked window with bounded native data batches.

    A frozen factor ref alone is insufficient: its resolved FactorExpr, Job
    configuration, source version and next-Bar timing must all be proven.
    Until then this entry refuses factor execution rather than substituting a
    different factor or claiming original-paper performance.
    """
    if frozen_factor_ref is not None:
        raise NotImplementedError(
            "a ref alone is not a resolved frozen FactorExpr/Job; factor strategy disabled"
        )
    if not inputs or len(inputs) > 2 or not 1 <= max_input_bars <= 10_000:
        raise ValueError("probe requires one or two inputs and a small explicit bar cap")
    if not 1 <= batch_minutes <= 1_000:
        raise ValueError("invalid streaming batch interval")
    if Path(output_dir).exists():
        raise FileExistsError(output_dir)

    from nautilus_trader import __version__ as nt_version
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig
    from nautilus_trader.execution import ExecutionEngineConfig
    from nautilus_trader.execution import DefaultFillModel
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import (
        AccountType,
        Currency,
        InstrumentId,
        Money,
        OmsType,
        PositionCostBasis,
        TraderId,
        Venue,
    )

    if nt_version != NAUTILUS_VERSION:
        raise RuntimeError(f"NautilusTrader pin mismatch: {nt_version}")
    cost_basis = PositionCostBasis.from_str(position_cost_basis)
    opened = tuple(_load_input(item) for item in inputs)
    ids = tuple(row[2]["instrument_id"] for row in opened)
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate instrument")
    raw_basis_overrides = (
        {} if position_cost_basis_by_instrument is None
        else position_cost_basis_by_instrument
    )
    if not isinstance(raw_basis_overrides, Mapping):
        raise ValueError("position_cost_basis_by_instrument must be a mapping")
    unknown_basis_ids = set(raw_basis_overrides) - set(ids)
    if unknown_basis_ids:
        raise ValueError(
            "position-cost-basis exceptions are outside the frozen replay scope: "
            + ", ".join(sorted(map(str, unknown_basis_ids)))
        )
    basis_overrides = {
        instrument_id: PositionCostBasis.from_str(value)
        for instrument_id, value in raw_basis_overrides.items()
    }
    basis_overrides_for_receipt = {
        instrument_id: str(value).rsplit(".", 1)[-1]
        for instrument_id, value in raw_basis_overrides.items()
    }
    if isinstance(max_replay_days, bool) or not isinstance(max_replay_days, int) or max_replay_days <= 0:
        raise ValueError("max_replay_days must be a positive integer")
    preflight_catalogs(opened, max_input_bars=max_input_bars)
    first_ns = min(int(row[2]["first_event_ns"]) for row in opened)
    first_available_ns = min(int(row[2]["first_available_ns"]) for row in opened)
    last_ns = max(int(row[2]["last_event_ns"]) for row in opened)
    if last_ns - first_ns > max_replay_days * 86_400 * 1_000_000_000:
        raise ValueError(f"isolated replay window exceeds {max_replay_days} days")
    venue = Venue("CFFEX")
    started = time.perf_counter()
    engine = BacktestEngine(config=BacktestEngineConfig(
        trader_id=TraderId.from_str("FT-PROBE-001"),
        shutdown_on_error=True,
        exec_engine=ExecutionEngineConfig(
            position_cost_basis=cost_basis,
            position_cost_basis_by_instrument={
                InstrumentId.from_str(instrument_id): basis
                for instrument_id, basis in basis_overrides.items()
            },
        )))
    try:
        # Test-only account settings.  No fee/margin inference from prices.
        engine.add_venue(
            venue=venue, oms_type=OmsType.NETTING,
            account_type=AccountType.MARGIN, base_currency=Currency.from_str("CNY"),
            starting_balances=[Money.from_str("1000000 CNY")],
            fill_model=(DefaultFillModel(
                prob_fill_on_limit=1.0, prob_slippage=0.0,
            ) if synthetic_order_probe else None),
            fee_model=MakerTakerFeeModel(
                maker_rate=Decimal(0), taker_rate=Decimal(0)),
            liquidity_consumption=synthetic_order_probe,
        )
        for _, _, _, instrument in opened:
            engine.add_instrument(instrument)
        if synthetic_order_probe:
            from nautilus_trader.model import BarType, OrderSide, Quantity, TimeInForce
            from nautilus_trader.trading import Strategy

            class ProbeStrategy(Strategy):
                def __new__(cls, *args, **kwargs):
                    return super().__new__(cls)

                def __init__(self, instrument_id: str, bar_type: str):
                    super().__init__()
                    self.instrument_id = instrument_id
                    self.bar_type = BarType.from_str(bar_type)
                    self.seen = 0
                    self.submitted = 0
                    self.pending = False
                    self.expected_fill_prices: list[str] = []

                def on_start(self) -> None:
                    self.subscribe_bars(self.bar_type)

                def on_bar(self, bar) -> None:
                    if self.pending:
                        self.expected_fill_prices.append(str(bar.open))
                        self.pending = False
                    self.seen += 1
                    if self.seen not in (2, 5):
                        return
                    side = (
                        OrderSide.BUY if self.seen == 2 else OrderSide.SELL
                    )
                    order = self.order_factory.market(
                        instrument_id=bar.bar_type.instrument_id,
                        order_side=side,
                        quantity=Quantity.from_str("1"),
                        time_in_force=TimeInForce.AT_THE_OPEN,
                    )
                    self.submit_order(order)
                    self.submitted += 1
                    self.pending = True

            probe_strategy = ProbeStrategy(ids[0], opened[0][2]["bar_type"])
            engine.add_strategy(probe_strategy)
        else:
            probe_strategy = None

        replay = replay_catalog_batches(
            engine, opened, max_input_bars=max_input_bars,
            batch_minutes=batch_minutes, max_batch_bars=max_batch_bars,
            daily_settlement_instrument_ids=daily_settlement_instrument_ids,
        )
        processed, batches, largest_batch = (replay[key] for key in
                                             ("bars", "batch_count", "max_batch_bars"))
        largest_event_batch = largest_batch
        timeline_first_ns = first_available_ns
        next_bar_open_orders = probe_strategy.submitted if probe_strategy is not None else 0
        expected_probe_fill_prices = probe_strategy.expected_fill_prices if probe_strategy is not None else []
        result = engine.get_result()
        probe_fill_prices: tuple[str, ...] = ()
        if synthetic_order_probe:
            fills = engine.generate_order_fills_report()
            probe_fill_prices = tuple(str(value) for value in fills["avg_px"].tolist())
            expected_prices = tuple(expected_probe_fill_prices)
            if len(probe_fill_prices) != len(expected_prices):
                raise RuntimeError(
                    "next-Bar-open probe did not fill every submitted market order"
                )
            for actual, expected_price in zip(probe_fill_prices, expected_prices, strict=True):
                if Decimal(actual) != Decimal(expected_price):
                    raise RuntimeError(
                        f"next-open fill {actual} differs from opening quote {expected_price}"
                    )
        reports = {}
        if report_outputs:
            reports = export_backtest_reports(
                engine, Path(output_dir), venue=venue, output_requests=report_outputs,
            )
        receipt = ReplayReceipt(
            schema_version=3, engine=f"NautilusTrader {nt_version}",
            mode="synthetic_order_probe" if synthetic_order_probe else "market_only",
            factor_claim="none; no frozen FactorExpr/Job supplied",
            input_receipts=tuple(str(row[0] / "factor_tester_catalog_receipt.json")
                                 for row in opened),
            instrument_ids=ids, input_bars=processed,
            next_bar_open_orders=next_bar_open_orders,
            first_event_ns=timeline_first_ns, last_event_ns=last_ns,
            position_cost_basis=str(cost_basis).rsplit(".", 1)[-1],
            position_cost_basis_by_instrument=basis_overrides_for_receipt,
            batch_count=batches, max_batch_bars=largest_batch,
            max_batch_events=largest_event_batch,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 3),
            process_peak_rss_bytes=_rss_bytes(),
            native_iterations=result.iterations,
            native_orders=result.total_orders,
            native_positions=result.total_positions,
            native_settlements=int(replay.get("settlements", 0)),
            source_inputs=tuple(replay.get("source_inputs", ())),
            probe_fill_prices=probe_fill_prices,
            execution_assumptions=(
                (
                    "Signal is formed in a completed Bar callback; the market order is submitted with AT_THE_OPEN.",
                    "NautilusTrader matches it on the next Bar's native open leg at that Bar.open.",
                    "The native Bar matching book and liquidity_consumption setting cap the open-leg volume shared by orders.",
                    "The timing probe pins Nautilus DefaultFillModel slippage to zero to verify the exact open price; production slippage must be frozen through a compatible FillModel policy.",
                    "This uses NautilusTrader's OHLC volume allocation at the open leg; it is not a configurable whole-Bar participation-rate cap.",
                ) if synthetic_order_probe else (
                    "No order execution requested; source bars are replayed directly without synthetic quotes.",
                )
            ),
            reports=reports,
        )
        if write_replay_receipt:
            if not report_outputs:
                Path(output_dir).mkdir(parents=True)
            (Path(output_dir) / "replay_receipt.json").write_text(
                json.dumps(asdict(receipt), ensure_ascii=False, sort_keys=True, indent=2) + "\n",
                encoding="utf-8",
            )
        return receipt
    finally:
        engine.dispose()
