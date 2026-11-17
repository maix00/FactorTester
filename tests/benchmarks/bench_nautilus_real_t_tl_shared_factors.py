"""Measure one shared Alpha plan across two real T/TL strategies.

This complements the single-strategy policy matrix: both strategies consume
the same rolling factor DAG in one Nautilus Engine run. Temporary catalogs and
reports stay under /tmp and are removed on exit.
"""

from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.services.nautilus_bridge.catalog_staging import (
    build_run_spec_session_calendar,
)
from server.services.nautilus_bridge.replay.routed_catalogs import catalog_set_inputs
from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup
from sources.LocalCNFutures import nautilus_catalog as source_catalog
from tests.benchmarks import bench_nautilus_real_t_tl_policy_matrix as baseline
from tools.factors.adapters.alpha.columns import CLOSE_RAW

MAX_TEMP_BYTES = 128 * 1024 * 1024
QUERY_MEMORY_BYTES = 256 * 1024 * 1024
STRATEGY_IDS = ("shared-low-group", "shared-high-group")


def _strategies(products: tuple[str, ...]) -> list[dict]:
    signal = CLOSE_RAW.rolling(2).semantics(min_periods=1).mean()
    factor_ref = "factor:v2:" + "a" * 43
    return [
        {
            "strategy_id": strategy_id,
            "products": products,
            "factor_bindings": {"signal": signal},
            "factor_refs": {"signal": factor_ref},
            "family": CrossSectionalGroup(
                2,
                group_index,
                position_policy="rebalance_to_target",
                allocation_policy="equal_notional",
            ),
        }
        for strategy_id, group_index in zip(STRATEGY_IDS, (1, 2), strict=True)
    ]


def _fill_members(fill_path: Path) -> tuple[set[str], set[str]]:
    strategy_ids: set[str] = set()
    instrument_ids: set[str] = set()
    with baseline._open_csv(fill_path) as stream:
        for row in csv.DictReader(stream):
            strategy_ids.add(row["strategy_id"])
            instrument_ids.add(row["instrument_id"])
    return strategy_ids, instrument_ids


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-utc", default="2025-01-01T00:00:00Z")
    parser.add_argument("--end-utc", default="2025-04-01T00:00:00Z")
    args = parser.parse_args(argv)
    # Validate the window before staging from the local Bundle.
    from server.services.nautilus_bridge.catalog_staging import _ns

    start_ns, end_ns = _ns(args.start_utc), _ns(args.end_utc)
    if start_ns >= end_ns:
        parser.error("--start-utc must precede --end-utc")

    staging_started = time.perf_counter()
    with tempfile.TemporaryDirectory(
        prefix="nautilus-443-tt-shared-", dir="/tmp"
    ) as raw:
        root = Path(raw)
        catalogs = source_catalog.stage_catalogs(
            baseline._request(
                root / "catalogs",
                start_utc=args.start_utc,
                end_utc=args.end_utc,
            )
        )
        staging_seconds = time.perf_counter() - staging_started
        staged_bytes = baseline._dir_bytes(root / "catalogs")
        if staged_bytes > MAX_TEMP_BYTES:
            raise RuntimeError(f"staged catalogs exceed {MAX_TEMP_BYTES} bytes")
        inputs, execution_inputs, routes, typed = catalog_set_inputs(catalogs)
        products = tuple(sorted(inputs))
        product_codes = {
            ref.product_ref.rsplit("/", 1)[-1].split("::", 1)[0]
            for ref in typed.signal_refs
        }
        if product_codes != {"T.CFE", "TL.CFE"} or len(typed.signal_refs) != 2:
            raise AssertionError(f"expected frozen T/TL signals, got {products!r}")
        physical_ids = {
            json.loads(
                (
                    Path(ref.catalog_dir) / "factor_tester_catalog_receipt.json"
                ).read_text(encoding="utf-8")
            )["instrument_id"]
            for ref in typed.refs
        }
        signal_ids = {ref.instrument_id for ref in typed.signal_refs}
        calendar = build_run_spec_session_calendar(catalogs=catalogs)
        strategies = _strategies(products)
        modes: dict[str, dict] = {}
        peak_artifact_bytes = staged_bytes

        for mode in ("incremental", "precomputed"):
            report_dir = root / f"reports-{mode}"
            trace_path = root / f"{mode}-factors.jsonl"
            started = time.perf_counter()
            result = run_strategy_families_replay(
                inputs=inputs,
                strategies=strategies,
                output_dir=report_dir,
                max_bars=baseline.MAX_REPLAY_BARS,
                max_total_bars=baseline.MAX_REPLAY_BARS,
                execution_plan=baseline._execution_plan(
                    STRATEGY_IDS,
                    mode,
                    start_utc=args.start_utc,
                    end_utc=args.end_utc,
                ),
                session_calendar=calendar,
                batch_minutes=2_048,
                inspect_outputs=True,
                execution_inputs=execution_inputs,
                execution_routes=routes,
                factor_mode=mode,
                trace_path=trace_path,
                query_memory_limit_bytes=QUERY_MEMORY_BYTES,
                report_outputs=frozenset({"backtest_orders", "backtest_fills"}),
                bypass_engine_logging=True,
            )
            elapsed = time.perf_counter() - started
            paths = baseline._verify_report_artifacts(report_dir, {"orders.csv", "fills.csv"})
            orders, fills = baseline._summarize_ledgers(paths["orders.csv"], paths["fills.csv"])
            strategy_ids, execution_ids = _fill_members(paths["fills.csv"])
            filled_consumers = {
                expected
                for expected in STRATEGY_IDS
                if any(
                    actual == expected or actual.startswith(expected + "-")
                    for actual in strategy_ids
                )
            }
            if filled_consumers != set(STRATEGY_IDS):
                raise AssertionError(f"both strategies must fill: {strategy_ids}")
            if not execution_ids or not execution_ids <= physical_ids:
                raise AssertionError("fills must target frozen physical contracts only")
            if execution_ids & signal_ids:
                raise AssertionError("factor signal instruments cannot receive fills")
            if not orders["rows"] or not fills["rows"]:
                raise AssertionError(
                    f"{mode} shared replay produced no orders or fills"
                )
            if (
                result["factor_actors"] != 1
                or result["python_factor_bar_callbacks"] != 0
            ):
                raise AssertionError(
                    "shared factor execution left the single Rust actor path"
                )
            if result["trading_replay_passes"] != 1:
                raise AssertionError(
                    "each factor mode must use one Nautilus trading replay"
                )
            if mode == "precomputed":
                if result["factor_precompute_passes"] != 1:
                    raise AssertionError(
                        "shared precompute must execute once for both strategies"
                    )
                if not 0 < result["precomputed_factor_rows"] <= result["bars"]:
                    raise AssertionError(
                        "shared precompute rows exceed its single event stream"
                    )
                if (
                    not 0
                    < result["precomputed_factor_bytes"]
                    <= result["precomputed_factor_byte_budget"]
                ):
                    raise AssertionError("shared precompute exceeded its byte budget")
            elif (
                result["factor_precompute_passes"] or result["precomputed_factor_rows"]
            ):
                raise AssertionError("incremental mode unexpectedly ran precompute")

            modes[mode] = {
                "elapsed_seconds": round(elapsed, 3),
                "bars": result["bars"],
                "orders": orders,
                "fills": fills,
                "factor_actors": result["factor_actors"],
                "factor_plan_nodes": result["factor_plan_nodes"],
                "strategy_publications": result["strategy_publications"],
                "filled_strategy_ids": sorted(strategy_ids),
                "factor_precompute_passes": result["factor_precompute_passes"],
                "precomputed_factor_rows": result["precomputed_factor_rows"],
                "precomputed_factor_bytes": result["precomputed_factor_bytes"],
                "factor_trace_sha256": baseline._sha256_file(trace_path),
                "execution_instrument_ids": sorted(execution_ids),
            }
            peak_artifact_bytes = max(peak_artifact_bytes, baseline._dir_bytes(root))
            if peak_artifact_bytes > MAX_TEMP_BYTES:
                raise RuntimeError(f"temporary artifacts exceed {MAX_TEMP_BYTES} bytes")
            shutil.rmtree(report_dir)
            trace_path.unlink()

        for field in ("factor_trace_sha256",):
            if modes["incremental"][field] != modes["precomputed"][field]:
                raise AssertionError(f"factor modes differ in {field}")
        for section in ("orders", "fills"):
            if (
                modes["incremental"][section]["semantic_sha256"]
                != modes["precomputed"][section]["semantic_sha256"]
            ):
                raise AssertionError(f"factor modes differ in {section} semantics")

        output = {
            "acceptance_scope": "real LocalCNFutures T/TL MIN1 data, two strategies sharing one Alpha DAG, actual Nautilus matching",
            "window_utc": [args.start_utc, args.end_utc],
            "runtime": baseline._runtime_info(),
            "continuous_products": [
                {
                    "series_ref": ref.series_ref,
                    "bars": json.loads(
                        (
                            Path(ref.catalog_dir)
                            / "factor_tester_signal_catalog_receipt.json"
                        ).read_text(encoding="utf-8"),
                    )["selected_count"],
                }
                for ref in typed.signal_refs
            ],
            "physical_contracts": len(typed.refs),
            "factor_mode_parity": True,
            "factor_modes": modes,
            "staging_seconds": round(staging_seconds, 3),
            "staged_catalog_bytes": staged_bytes,
            "temporary_artifact_bytes_peak": peak_artifact_bytes,
            "temporary_artifact_byte_budget": MAX_TEMP_BYTES,
            "catalog_query_memory_limit_bytes": QUERY_MEMORY_BYTES,
            "process_peak_rss_bytes": baseline._peak_rss_bytes(),
        }
    output["temporary_artifacts_removed"] = True
    print(json.dumps(output, sort_keys=True))


if __name__ == "__main__":
    main()
