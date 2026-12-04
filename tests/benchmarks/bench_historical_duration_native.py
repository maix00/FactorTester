"""Compare a locally re-frozen duration chain on raw T/TL and native roll prices."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import multiprocessing
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from server.services.factor_inputs.resolver import _resolve_frozen_factor
from server.services.nautilus_bridge.catalog_staging import _ns, build_run_spec_session_calendar
from server.services.nautilus_bridge.replay.factor_planning import (
    _required_adjustment_data_columns,
    _required_adjustment_input_plans,
    _required_adjustment_operators,
    build_adjustment_ratio_overrides,
)
from server.services.nautilus_bridge.replay.routed_catalogs import catalog_set_inputs
from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
from server.services.nautilus_bridge.strategy_families import ThresholdState, margin_target_ratio
from sources.LocalCNFutures import nautilus_catalog as source_catalog
from tests.benchmarks.bench_nautilus_real_t_tl_policy_matrix import (
    MAX_ARTIFACT_BYTES,
    MAX_REPLAY_BARS,
    _dir_bytes,
    _execution_plan,
    _isolated_shared_cache,
    _local_data_io,
    _open_csv,
    _peak_rss_bytes,
    _request,
    _runtime_info,
    _summarize_ledgers,
    _verify_report_artifacts,
    _write_receipt,
)
from traderesearch_data.nautilus import CatalogSet
from traderesearch_data.execution import BundleInstallation


def stage_raw_catalogs(root: Path, start: str, end: str) -> tuple:
    request = _request(root, start_utc=start, end_utc=end)
    installation = BundleInstallation(
        "duration-diagnostic", "duration-diagnostic", "historical-duration",
        request.bundle_id, request.bundle_version, request.bundle_fingerprint, "platform",
    )
    signals, executions = request.staging_requests
    catalogs = source_catalog.stage_catalogs(replace(
        request,
        source_authority=installation.installation_ref,
        source_manager_id=installation.authority,
        source_node_id=installation.node_id,
        source_installation_ref=installation.installation_ref,
        staging_requests=(
            replace(signals, paths=tuple(
                path.replace("::primary_causal_back_adjusted", "::primary_raw")
                for path in signals.paths
            )),
            executions,
        ),
    ))
    return (catalogs.refs, catalogs.signal_refs, catalogs.execution_routes), _peak_rss_bytes()


def bind_native_roll_prices(expression, signal_refs, products):
    operators = _required_adjustment_operators((expression,))
    plans = _required_adjustment_input_plans(
        (expression,), products=products, factor_mode="precomputed",
    )
    columns = _required_adjustment_data_columns((expression,), adjustment_input_plans=plans)
    if not operators or plans or columns:
        raise ValueError("duration diagnostic requires the native previous-close adjustment")
    by_series = {ref.series_ref: ref for ref in signal_refs}
    bindings = {}
    for ref in signal_refs:
        installation = BundleInstallation(
            ref.source_manager_id, ref.source_node_id, "historical-duration",
            ref.bundle_id, ref.bundle_version, ref.bundle_fingerprint, "platform",
        )
        if installation.installation_ref != ref.source_installation_ref:
            raise ValueError("diagnostic roll input belongs to another Bundle installation")
        bindings[ref.series_ref] = {
            "column_ref": {
                "kind": "native_column", "column": "CLOSE", "product_ref": ref.series_ref,
            },
            "source_ref": installation.source_ref(ref.member_id),
            "offer": {"installation": asdict(installation)},
        }

    def read_local_daily_inputs(**request):
        reference = request["column_ref"]
        signal = by_series[reference["product_ref"]]
        result = source_catalog.read_adjustment_inputs(
            offer=SimpleNamespace(product_ref=signal.series_ref, member_id=signal.member_id),
            **request,
        )
        return {
            **result, "column_ref": reference,
            "source_ref": bindings[signal.series_ref]["source_ref"],
            "node_id": signal.source_node_id,
        }

    result, metrics = build_adjustment_ratio_overrides(
        signal_refs=signal_refs, operators=operators, plans=plans, data_columns=columns,
        bound_inputs=tuple(bindings.values()),
        reader=read_local_daily_inputs,
    )
    if set(result) != {ref.product_ref for ref in signal_refs} or any(not pairs for pairs in result.values()):
        raise ValueError("duration diagnostic requires observed roll ratios for both products")
    return result, metrics


def trace_summary(path: Path, *, start_ns: int, product_count: int) -> dict:
    digest = hashlib.sha256()
    finite = [0] * product_count
    rows = 0
    with path.open("rb") as file:
        for line in file:
            data = json.loads(line)
            if data["available_at_ns"] < start_ns:
                continue
            digest.update(line)
            values = data["values"]
            if len(values) != product_count:
                raise ValueError("trace must contain one factor output per product")
            for index, value in enumerate(values):
                finite[index] += value is not None and math.isfinite(value)
            rows += 1
    if not all(finite):
        raise ValueError("diagnostic did not produce a finite result in the comparison period")
    return {"rows": rows, "finite_values": finite, "sha256": digest.hexdigest()}



def bind_catalog_fees(catalogs: CatalogSet, database: Path):
    import pandas as pd
    from server.services.nautilus_bridge.catalog_fees import freeze_catalog_fee_schedule
    from server.services.nautilus_bridge.historical_fees import (
        native_fee_schedule_payload, native_fee_schedule_ref,
    )
    from server.services.nautilus_bridge.trading_fields import (
        HistoricalTradingFieldBinding, bind_trading_field_source,
    )
    from tests.nautilus_source_fixture import resolved_contract_minute_source
    from tools.data.field_history import HISTORICAL_FIELD_TABLE, load_market_rule_field_provider
    from tools.data.sqlite.db import connect_sqlite

    started = time.perf_counter()
    resolved = resolved_contract_minute_source()
    member = resolved.member
    source = bind_trading_field_source(replace(
        resolved, bundle_related_members=tuple(member.trading_field_related_members),
    ))
    with connect_sqlite(database, readonly=True) as connection:
        frame = pd.read_sql_query(
            f"SELECT * FROM {HISTORICAL_FIELD_TABLE} WHERE instrument IN ('T','TL')"
            " OR (instrument = '*' AND exchange = 'CFFEX')", connection,
        )
    provider = load_market_rule_field_provider(frame=frame, include_openctp_latest=False)
    binding = HistoricalTradingFieldBinding(
        source, member.trading_field_provider_ref, member.trading_field_effective_clock, provider,
    )
    schedules = {}
    for ref in catalogs.refs:
        receipt = json.loads((Path(ref.catalog_dir) / "factor_tester_catalog_receipt.json").read_text())
        if receipt["contract_uid"] != ref.contract_uid or receipt["member_id"] != ref.member_id:
            raise ValueError("physical fee receipt differs from staged catalog reference")
        schedules[receipt["instrument_id"]] = freeze_catalog_fee_schedule(binding=binding, receipt=receipt)
    ref = native_fee_schedule_ref(native_fee_schedule_payload(schedules))
    return {"CFFEX": schedules}, {
        "fee_schedule_ref": ref, "provider": binding.provider_ref,
        "contracts": len(schedules), "rules": sum(map(len, schedules.values())),
        "seconds": round(time.perf_counter() - started, 3),
    }


def commission_total(path: Path) -> Decimal:
    total = Decimal(0)
    with _open_csv(path) as stream:
        for row in csv.DictReader(stream):
            amount, currency = row["commission"].split()
            if currency != "CNY":
                raise ValueError("unexpected T/TL commission currency")
            total += Decimal(amount)
    return total


def checked_ledger_bounds(path: Path, *, field: str, start_ns: int, end_ns: int) -> tuple[int, int]:
    first, last = None, None
    with _open_csv(path) as stream:
        for row in csv.DictReader(stream):
            value = row[field]
            at = int(value) if value.isdecimal() else _ns(value)
            if not start_ns <= at <= end_ns:
                raise ValueError(
                    f"{path.name} contains an event outside the formal trading window: "
                    f"{at} is outside [{start_ns}, {end_ns}]"
                )
            first = at if first is None else min(first, at)
            last = at if last is None else max(last, at)
    if first is None or last is None:
        raise ValueError(f"{path.name} has no event clocks to verify")
    return first, last


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--factors", type=Path, required=True)
    parser.add_argument("--data-start", required=True)
    parser.add_argument("--compare-from", required=True, help="formal trading and comparison start")
    parser.add_argument("--end", required=True)
    parser.add_argument("--historical-fee-db", type=Path)
    parser.add_argument("--entry-threshold", type=float, default=0.0)
    parser.add_argument("--exit-threshold", type=float, default=0.0)
    parser.add_argument("--side-mode", choices=("long_only", "short_only", "long_short"), default="long_only")
    parser.add_argument("--margin-target-ratio", type=float, default=0.0)
    parser.add_argument("--receipt", type=Path,
                        help="atomically save a successful diagnostic after mode comparison")
    args = parser.parse_args()
    start_ns, end_ns = _ns(args.compare_from), _ns(args.end)
    if not _ns(args.data_start) < start_ns < end_ns:
        parser.error("require data start < comparison start < end")
    try:
        family = ThresholdState(entry=args.entry_threshold, exit=args.exit_threshold, side_mode=args.side_mode)
        margin_target = margin_target_ratio(args.margin_target_ratio)
    except ValueError as exc:
        parser.error(str(exc))
    frozen = json.loads(args.factors.read_text())
    records = {row["ref"]: row for row in frozen["factors"]}
    factor = _resolve_frozen_factor(
        records[frozen["signal_ref"]], username="alice", frozen_by_ref=records,
    )
    with tempfile.TemporaryDirectory(prefix="tr443-duration-native-", dir="/tmp") as scratch:
        root = Path(scratch)
        with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
            refs, staging_peak = pool.submit(
                stage_raw_catalogs, root / "catalogs", args.data_start, args.end,
            ).result()
        catalogs = CatalogSet(*refs)
        artifact_peak = _dir_bytes(root)
        if artifact_peak > MAX_ARTIFACT_BYTES:
            raise ValueError("diagnostic catalogs exceed the acceptance disk budget")
        fee_schedules, fee_metrics = (
            bind_catalog_fees(catalogs, args.historical_fee_db)
            if args.historical_fee_db else (None, {})
        )
        inputs, execution_inputs, routes, typed = catalog_set_inputs(catalogs)
        products = tuple(inputs)
        prices, input_metrics = bind_native_roll_prices(factor.expr, typed.signal_refs, products)
        calendar = build_run_spec_session_calendar(catalogs=catalogs)
        strategy_id = "Duration-Diagnostic"
        strategy = {
            "strategy_id": strategy_id, "products": products,
            "factor_bindings": {"signal": factor.expr},
            "factor_refs": {"signal": frozen["signal_ref"]},
            "family": family,
            "margin_target_ratio": margin_target,
        }
        results = {}
        with _isolated_shared_cache(root), _local_data_io(root) as data_io:
            for mode in ("incremental", "precomputed"):
                trace = root / f"{mode}.jsonl"
                reports = root / f"reports-{mode}"
                started = time.perf_counter()
                result = run_strategy_families_replay(
                    inputs=inputs, execution_inputs=execution_inputs, execution_routes=routes,
                    strategies=[strategy], output_dir=reports,
                    execution_plan=_execution_plan(
                        (strategy_id,), mode, start_utc=args.compare_from, end_utc=args.end,
                        historical_fee_ref=fee_metrics.get("fee_schedule_ref"),
                    ),
                    historical_fee_schedules=fee_schedules,
                    session_calendar=calendar, trace_path=trace, trace_max_bytes=64 * 1024**2,
                    max_total_bars=MAX_REPLAY_BARS, batch_minutes=2048,
                    adjustment_ratio_overrides=prices, adjustment_input_metrics=input_metrics,
                    query_memory_limit_bytes=96 * 1024**2, input_transport="shared",
                    bypass_engine_logging=True,
                    report_outputs=frozenset({"backtest_orders", "backtest_fills"}),
                )
                if result["factor_precompute_passes"] != (mode == "precomputed"):
                    raise ValueError("duration replay took the wrong factor execution path")
                paths = _verify_report_artifacts(reports, {"orders.csv", "fills.csv"})
                orders, fills = _summarize_ledgers(paths["orders.csv"], paths["fills.csv"])
                if not fills["rows"] or orders["rows"] != result["orders"]:
                    raise ValueError("duration replay requires nonempty native fills and verified orders")
                order_bounds = checked_ledger_bounds(
                    paths["orders.csv"], field="ts_init", start_ns=start_ns, end_ns=end_ns,
                )
                fill_bounds = checked_ledger_bounds(
                    paths["fills.csv"], field="ts_event", start_ns=start_ns, end_ns=end_ns,
                )
                artifact_peak = max(artifact_peak, _dir_bytes(root))
                if artifact_peak > MAX_ARTIFACT_BYTES:
                    raise ValueError("duration replay artifacts exceed the acceptance disk budget")
                total_fee = commission_total(paths["fills.csv"])
                if fee_schedules and (total_fee <= 0 or result["additional_events"] <= 0):
                    raise ValueError("exchange fee diagnostic requires commissions and close events")
                results[mode] = {
                    "commission_cny": str(total_fee),
                    "inventory_roll_events": result["additional_events"],
                    "bars": result["bars"], "orders": result["orders"], "fills": fills["rows"],
                    "orders_sha256": orders["semantic_sha256"],
                    "fills_sha256": fills["semantic_sha256"],
                    "order_clock_bounds_ns": order_bounds,
                    "fill_clock_bounds_ns": fill_bounds,
                    "native_plan_nodes": result["factor_plan_nodes"],
                    "precompute_passes": result["factor_precompute_passes"],
                    "seconds": round(time.perf_counter() - started, 3),
                    "process_peak_rss": _peak_rss_bytes(),
                    "comparison": trace_summary(
                        trace, start_ns=start_ns, product_count=len(products),
                    ),
                }
                trace.unlink()
        parity_fields = ("comparison", "orders_sha256", "fills_sha256", "commission_cny")
        matches = {field: results["incremental"][field] == results["precomputed"][field]
                   for field in parity_fields}
        output = {
            "scope": "locally re-frozen factors, native roll and diagnostic strategy",
            "runtime": _runtime_info(),
            "factor_input_sha256": hashlib.sha256(args.factors.read_bytes()).hexdigest(),
            "factor_source_sha256": frozen["source_sha256"],
            "historical_source_evidence": frozen.get("historical_source_evidence"),
            "threshold": {"entry": family.entry, "exit": family.exit, "side_mode": family.side_mode},
            "margin_target_ratio": margin_target,
            "data_start_utc": args.data_start, "formal_window_utc": [args.compare_from, args.end],
            "roll_ratio_counts": {key: len(value) for key, value in prices.items()},
            "adjustment_inputs": input_metrics, "fees": fee_metrics, "modes": results, "parity": matches,
            "staging_process_peak_rss": staging_peak, "temporary_artifact_bytes_peak": artifact_peak,
            "data_io_process_peak_rss": data_io["peak_rss_bytes"],
        }
        if not all(matches.values()):
            raise SystemExit("native duration outputs or ledgers differ across modes")
    if args.receipt is not None:
        _write_receipt(args.receipt, output)
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
