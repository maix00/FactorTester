"""Real T/TL roll acceptance for Rust precomputed and incremental factors.

This diagnostic reads only the local LocalCNFutures Bundle, stages bounded
windows around observed T and TL contract changes, and compares the bridge's
Rust precompute pass with Nautilus' native incremental adjusted-Bar stream.
It is intentionally not an original-research Job or production-load test.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import platform
import resource
import sys
import tempfile
import time
from dataclasses import replace
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from alpha.factor import (
    ColumnRef as AlphaColumnRef,
)
from alpha.factor import (
    ContinuousAdjustmentOperator,
    adjust_column,
)

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.services.nautilus_bridge.replay.factor_planning import (
    build_adjustment_ratio_overrides,
)
from server.services.nautilus_bridge.catalog_staging import _ns
from server.services.nautilus_bridge.replay.run_spec import _catalog_set_inputs
from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
from server.services.nautilus_bridge.replay.factor_planning import (
    _required_adjustment_data_columns,
    _required_adjustment_input_plans,
    _required_adjustment_operators,
)
from server.services.nautilus_bridge.strategy_families import ThresholdState
from sources.LocalCNFutures import nautilus_catalog as source_catalog
from tests.server.bench_nautilus_real_roll_route import _request, _timestamp_ns
from tools.data.types import DataColumn
from traderesearch_data.nautilus import CatalogStagingRequest

SCENARIOS = (
    # Each window deliberately includes the overnight/no-update gap before
    # the source-observed first Bar for the new contract.
    ("T", "2024-02-20T07:10:00Z", "2024-02-21T01:38:00Z"),
    ("TL", "2024-02-19T07:10:00Z", "2024-02-20T01:38:00Z"),
)
SAMPLE_COUNT = 3


def _diagnostic_execution_plan(strategy_id: str, factor_mode: str):
    from server.services.nautilus_bridge.config import (
        compile_frozen_execution_plan,
        freeze_instrument_execution_policy,
    )

    capital = "10000000"
    return compile_frozen_execution_plan(
        {
            "factor_mode": factor_mode,
            "factor_warmup": {"mode": "disabled", "diagnostic_only": True},
            "data_source_ref": "local:T-TL-roll-adjustment-diagnostic",
            "source_version": "sha256:" + "3" * 64,
            "product_scope_refs": ["product-group:all"],
            "instrument_execution_policy": freeze_instrument_execution_policy(
                preset="basic",
            ).manifest(),
            "start_utc": "2024-01-01T00:00:00Z",
            "end_utc": "2025-01-01T00:00:00Z",
            "bar_end_timestamps": True,
            "execution_price_basis": "open",
            "execution_timing": "next_bar_open",
            "initial_capital_major": capital,
            "base_currency": "CNY",
            "account_model": "one_account_per_venue",
            "execution_model": "one_backtest_engine_per_run",
            "shared_market_data": True,
            "venues": [{
                "name": "CFFEX", "account_type": "MARGIN", "oms_type": "HEDGING",
                "starting_balances": [f"{capital} CNY"], "base_currency": "CNY",
                "native_config": {"fee_model": {"type": "zero"}},
            }],
            "strategy_venue_bindings": [{
                "strategy_id": strategy_id,
                "venue_ids": ["CFFEX"],
                "product_scope_refs": ["product-group:all"],
            }],
        },
        feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )


def _request_for(product: str, start: str, end: str, target_root: Path):
    base = _request(target_root)
    return replace(
        base,
        staging_requests=(
            CatalogStagingRequest((
                (
                "Product/Futures/ContinuousSeries/_products/"
                    f"{product}.CFE::primary_raw"
                ),
            ), role="signal"),
            CatalogStagingRequest((
                f"Product/Futures/CNFutures/_products/{product}.CFE",
            ), role="execution"),
        ),
        start_utc=start,
        end_utc=end,
        start_ns=_ns(start),
        end_ns=_ns(end),
        max_input_bars=256,
    )


def _percentile95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _fills(report_dir: Path) -> tuple[tuple[str, ...], ...]:
    with (report_dir / "fills.csv").open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    return tuple(tuple(str(row[name]) for name in (
        "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
    )) for row in rows)


def _assert_roll(fills, route_rows, expected_uids: tuple[str, str]) -> None:
    uids = tuple(str(row["contract_uid"]) for row in route_rows)
    if uids != expected_uids:
        raise AssertionError(f"{uids!r} != expected roll {expected_uids!r}")
    observed_at = int(route_rows[1]["observed_at_ns"])
    old_contract = f"{expected_uids[0].split('|')[-2]}{expected_uids[0].split('|')[-1]}.CFFEX"
    new_contract = f"{expected_uids[1].split('|')[-2]}{expected_uids[1].split('|')[-1]}.CFFEX"
    old_entry = [
        row for row in fills
        if row[0] == old_contract
        and row[1] == "BUY" and _timestamp_ns(row[4]) < observed_at
    ]
    old_close = [
        row for row in fills
        if row[0] == old_contract
        and row[1] == "SELL" and _timestamp_ns(row[4]) >= observed_at
    ]
    new_entry = [
        row for row in fills
        if row[0] == new_contract
        and row[1] == "BUY" and _timestamp_ns(row[4]) >= observed_at
    ]
    if not old_entry or not old_close or not new_entry:
        raise AssertionError("roll must fill old entry, old close, then new entry")
    if min(_timestamp_ns(row[4]) for row in new_entry) < max(
        _timestamp_ns(row[4]) for row in old_close
    ):
        raise AssertionError("new contract position opened before old position closed")


def _run_case(
    product: str, start: str, end: str, *, adjustment_case: str,
) -> dict[str, object]:
    if adjustment_case not in {"generate_main_default", "composite_settlement_times_two"}:
        raise ValueError("unknown roll adjustment acceptance case")
    expected_uids = (
        f"CFFEX|F|{product}|2403",
        f"CFFEX|F|{product}|2406",
    )
    with tempfile.TemporaryDirectory(
        prefix=f"ft443-{product.lower()}-{adjustment_case}-", dir="/tmp",
    ) as raw:
        root = Path(raw)
        staging_started = time.perf_counter()
        catalog_set = source_catalog.stage_catalogs(
            _request_for(product, start, end, root / "catalogs"),
        )
        staging_seconds = time.perf_counter() - staging_started
        inputs, execution_inputs, execution_routes, typed = _catalog_set_inputs(catalog_set)
        if len(inputs) != 1 or len(typed.refs) != 2:
            raise AssertionError("real roll window must stage one signal and two listed contracts")
        signal_ref = typed.signal_refs[0]
        signal_receipt = json.loads(
            (signal_ref.catalog_dir / "factor_tester_signal_catalog_receipt.json")
            .read_text(encoding="utf-8")
        )
        route_rows = sorted(
            signal_receipt["route_observations"],
            key=lambda row: max(int(row["effective_at_ns"]), int(row["observed_at_ns"])),
        )
        expected_route_count = 2
        if len(route_rows) != expected_route_count:
            raise AssertionError(f"{product} window has {len(route_rows)} route observations")

        if adjustment_case == "generate_main_default":
            operator = ContinuousAdjustmentOperator()
            numerator = denominator = AlphaColumnRef(DataColumn.CLOSE)
            direction = "forward"
            native_columns = ("CLOSE",)
            expected_reader_calls, expected_rust_evaluations = 1, 0
        else:
            operator = ContinuousAdjustmentOperator(
                direction="backward", anchor="first_contract",
            )
            # LocalCNFutures VWAP stores turnover-scaled values. Use a
            # price-valued settlement input for the composite Alpha Rust case.
            numerator = AlphaColumnRef(DataColumn.SETTLEMENT_PRICE) * 2
            denominator = AlphaColumnRef(DataColumn.CLOSE)
            direction = "backward"
            native_columns = ("SETTLEMENT_PRICE", "CLOSE")
            expected_reader_calls, expected_rust_evaluations = 2, 1
        adjustment = adjust_column(
            AlphaColumnRef(DataColumn.CLOSE), operator, direction=direction,
            ratio_numerator=numerator, ratio_denominator=denominator,
        )
        factor_expression = adjustment.rolling(2).semantics(min_periods=1).mean()
        adjustment_operators = _required_adjustment_operators((factor_expression,))
        if len(adjustment_operators) != 1:
            raise AssertionError("real adjusted factor must freeze one Alpha adjustment operator")
        adjustment_plans = _required_adjustment_input_plans(
            (factor_expression,), products=(signal_ref.product_ref,),
            factor_mode="precomputed",
        )
        adjustment_data_columns = _required_adjustment_data_columns(
            (factor_expression,), adjustment_input_plans=adjustment_plans,
        )
        native_refs = tuple({
            "kind": "native_column", "column": column,
            "product_ref": signal_ref.series_ref,
        } for column in native_columns)

        def read_local_daily_inputs(**request):
            result = source_catalog.read_adjustment_inputs(
                offer=SimpleNamespace(
                    product_ref=request["column_ref"]["product_ref"],
                    member_id=signal_ref.member_id,
                ),
                **request,
            )
            return {
                **result, "column_ref": request["column_ref"],
                "source_ref": f"Local/{signal_ref.source_installation_ref}",
                "node_id": signal_ref.source_node_id,
            }

        adjustment_overrides, input_metrics = build_adjustment_ratio_overrides(
            signal_refs=(signal_ref,),
            operators=adjustment_operators,
            plans=adjustment_plans, data_columns=adjustment_data_columns,
            bound_inputs=tuple({"column_ref": item} for item in native_refs),
            reader=read_local_daily_inputs,
            start_date=date(2024, 2, 18), end_date=date(2024, 2, 22),
        )
        if (input_metrics["source_reader_calls"] != expected_reader_calls
                or input_metrics["rust_plan_evaluations"] != expected_rust_evaluations
                or input_metrics["source_bytes"] <= 0):
            raise AssertionError(
                "real roll adjustment exceeded its bulk-read or Rust evaluation budget"
            )
        frozen_operator = adjustment_operators[0]
        expected_direction = (
            "forward" if adjustment_case == "generate_main_default" else "backward"
        )
        if (frozen_operator.get("direction") != expected_direction
                or (adjustment_case == "composite_settlement_times_two"
                    and not str(frozen_operator.get("ratio_numerator", "")).startswith("factor-param:"))
                or frozen_operator.get("ratio_denominator")
                != "new_contract_previous_trading_day_close"):
            raise AssertionError("real factor did not freeze the selected direction and ratio inputs")
        ratio_override_values = [
            {
                "product_ref": product_ref,
                "new_contract_uid": key[0],
                "effective_at_ns": key[1],
                "selector": key[2],
                "numerator": value[0],
                "denominator": value[1],
            }
            for product_ref, pairs in adjustment_overrides.items()
            for key, value in sorted(pairs.items())
        ]

        samples: dict[str, list[float]] = {"incremental": [], "precomputed": []}
        trace_hashes: dict[str, list[str]] = {"incremental": [], "precomputed": []}
        fills_by_mode: dict[str, tuple[tuple[str, ...], ...] | None] = {
            "incremental": None, "precomputed": None,
        }
        result_summaries: dict[str, list[dict[str, object]]] = {
            "incremental": [], "precomputed": [],
        }
        for mode in ("incremental", "precomputed"):
            for sample in range(SAMPLE_COUNT):
                report_dir = root / f"reports-{mode}-{sample}"
                trace_path = root / f"trace-{mode}-{sample}.jsonl"
                replay_started = time.perf_counter()
                result = run_strategy_families_replay(
                    inputs=inputs,
                    strategies=[{
                        "strategy_id": f"{product}-Roll-{mode}-{sample}",
                        "products": (signal_ref.product_ref,),
                        "factor_bindings": {
                            "signal": factor_expression,
                        },
                        "factor_refs": {"signal": "factor:v2:" + "c" * 43},
                        "family": ThresholdState(
                            entry=0.0, exit=0.0, side_mode="long_only",
                        ),
                    }],
                    output_dir=report_dir,
                    max_bars=64,
                    max_total_bars=256,
                    batch_minutes=4,
                    execution_inputs=execution_inputs,
                    execution_routes=execution_routes,
                    factor_mode=mode,
                    execution_plan=_diagnostic_execution_plan(
                        f"{product}-Roll-{mode}-{sample}", mode,
                    ),
                    trace_path=trace_path,
                    adjustment_ratio_overrides=adjustment_overrides,
                    adjustment_input_metrics=input_metrics,
                    report_outputs=frozenset({"backtest_fills"}),
                )
                samples[mode].append(time.perf_counter() - replay_started)
                trace_bytes = trace_path.read_bytes()
                trace_hashes[mode].append(hashlib.sha256(trace_bytes).hexdigest())
                if len(trace_bytes.splitlines()) != signal_receipt["selected_count"]:
                    raise AssertionError("native factor trace count differs from signal receipt")
                fills = _fills(report_dir)
                _assert_roll(fills, route_rows, expected_uids)
                if fills_by_mode[mode] is None:
                    fills_by_mode[mode] = fills
                elif fills_by_mode[mode] != fills:
                    raise AssertionError(f"{mode} orders/fills changed between samples")
                result_summaries[mode].append({
                    "replay_bars": result["bars"],
                    "orders": result["orders"],
                    "precomputed_factor_rows": result["precomputed_factor_rows"],
                    "factor_precompute_passes": result["factor_precompute_passes"],
                    "trading_replay_passes": result["trading_replay_passes"],
                    "batch_count": result["batch_count"],
                    "adjustment_input_metrics": result["adjustment_input_metrics"],
                })

        if len(set(trace_hashes["incremental"])) != 1:
            raise AssertionError("incremental factor trace changed between samples")
        if len(set(trace_hashes["precomputed"])) != 1:
            raise AssertionError("precomputed factor trace changed between samples")
        if trace_hashes["incremental"][0] != trace_hashes["precomputed"][0]:
            raise AssertionError("Rust precomputed and incremental traces differ")
        if fills_by_mode["incremental"] != fills_by_mode["precomputed"]:
            raise AssertionError("Rust precomputed and incremental orders/fills differ")

        catalog_bytes = 0
        source_bytes: dict[str, int] = {}
        for reference in (*typed.signal_refs, *typed.refs):
            receipt_name = (
                "factor_tester_signal_catalog_receipt.json"
                if hasattr(reference, "series_ref")
                else "factor_tester_catalog_receipt.json"
            )
            receipt = json.loads(
                (reference.catalog_dir / receipt_name).read_text(encoding="utf-8"),
            )
            source_bytes[str(receipt.get("source_path") or "source")] = int(
                receipt.get("source_bytes") or 0
            )
            catalog_bytes += sum(
                int(item["bytes"]) for item in receipt.get("catalog_files", ())
            )
        route_summary = [
            {
                key: row[key]
                for key in (
                    "contract_uid", "pre_contract_uid", "effective_at_ns",
                    "observed_at_ns", "mapping_ref",
                )
                if key in row
            }
            for row in route_rows
        ]
        return {
            "product": product,
            "adjustment_case": adjustment_case,
            "window_utc": [start, end],
            "signal_bars": int(signal_receipt["selected_count"]),
            "physical_contracts": len(typed.refs),
            "adjustment_operator": adjustment_operators[0],
            "adjustment_ratio_plan_count": len(adjustment_plans),
            "ratio_override_values": ratio_override_values,
            "route_observations": route_summary,
            "source_input_bytes": source_bytes,
            "staged_catalog_bytes": catalog_bytes,
            "staging_seconds": round(staging_seconds, 4),
            "samples_per_mode": SAMPLE_COUNT,
            "replay_seconds": {
                mode: {
                    "samples": [round(item, 4) for item in values],
                    "p50": round(sorted(values)[len(values) // 2], 4),
                    "p95": round(_percentile95(values), 4),
                }
                for mode, values in samples.items()
            },
            "factor_trace_sha256": trace_hashes["incremental"][0],
            "factor_trace_rows": int(signal_receipt["selected_count"]),
            "orders_and_fills_identical": True,
            "factor_mode_results": result_summaries,
            "fills": fills_by_mode["incremental"],
        }


def main() -> None:
    from nautilus_trader import __version__ as nautilus_version

    results = [
        _run_case(product, start, end, adjustment_case=adjustment_case)
        for product, start, end in SCENARIOS
        for adjustment_case in (
            "generate_main_default", "composite_settlement_times_two",
        )
    ]
    peak = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    if sys.platform.startswith("linux"):
        peak *= 1024
    print(json.dumps({
        "acceptance_scope": (
            "real local T and TL primary causal continuous series and listed contracts; "
            "diagnostic strategy/account rules"
        ),
        "machine": {
            "architecture": platform.machine(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "nautilus_trader": nautilus_version,
        },
        "cache_state": (
            "source staging performed once per product; three immediate replay samples per mode; "
            "OS page cache uncontrolled"
        ),
        "process_peak_rss_bytes": peak,
        "temporary_artifacts_removed": True,
        "results": results,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
