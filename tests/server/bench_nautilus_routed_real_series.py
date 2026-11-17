"""Bounded routed replay over real local T/TL continuous-series inputs.

This diagnostic exercises raw and causal back-adjusted series that share each
underlying Parquet source, then routes orders to listed contracts. The source
mapping clock is first-bar observation, and the strategy/account settings are
diagnostic; this is not a point-in-time return reproduction or paper Job.
"""

from __future__ import annotations

import csv
from dataclasses import asdict
import json
from pathlib import Path
import resource
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sources.LocalCNFutures import nautilus_catalog as source_catalog
from server.services.nautilus_bridge.catalog_staging import stage_run_spec_catalogs
from server.services.nautilus_bridge.replay.routed_catalogs import catalog_set_inputs
from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
from server.services.nautilus_bridge.strategy_families import ThresholdState
from tools.factors.adapters.alpha.columns import CLOSE
from tests.server.strategy_replay_support import sizing_execution_plan
from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.execution import BundleInstallation
from traderesearch_data.nautilus import CatalogSet


START_UTC = "2024-01-02T01:31:00Z"
END_UTC = "2024-01-02T01:38:00Z"
SERIES_PATHS = (
    "Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw",
    "Product/Futures/ContinuousSeries/_products/"
    "T.CFE::primary_causal_back_adjusted",
    "Product/Futures/ContinuousSeries/_products/TL.CFE::primary_raw",
    "Product/Futures/ContinuousSeries/_products/"
    "TL.CFE::primary_causal_back_adjusted",
)
PRODUCT_PATHS = (
    "Product/Futures/CNFutures/_products/T.CFE",
    "Product/Futures/CNFutures/_products/TL.CFE",
)


def _stage_bound_catalogs(target_root: Path) -> CatalogSet:
    manifest_path = ROOT / "sources/Local/bundle.json"
    bundle = parse_bundle_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
    member_id = "LocalCNFuturesContractMIN1"
    installation = BundleInstallation(
        authority="acceptance-manager", node_id="acceptance-node", installation_id="local-cnfutures",
        bundle_id=bundle.bundle_id, bundle_version=bundle.version,
        bundle_fingerprint=bundle_content_fingerprint(bundle), owner="platform",
    )
    binding = {
        "target": {"manager_id": installation.authority, "node_id": installation.node_id},
        "inputs": [{
            "requirement": {"product_ref": path},
            "offer": {"installation": asdict(installation)},
            "source_ref": installation.source_ref(member_id),
            "runtime_adapter": {"member_key": member_id, "frequency": "MIN1"},
        } for path in (*SERIES_PATHS, *PRODUCT_PATHS)],
    }
    return stage_run_spec_catalogs(
        staging_requests=[
            {"role": "signal", "paths": SERIES_PATHS},
            {"role": "execution", "paths": PRODUCT_PATHS},
        ],
        source_key="", frequency="MIN1", start_utc=START_UTC, end_utc=END_UTC,
        target_root=target_root, max_input_bars=2_048, execution_binding=binding,
    )


def main() -> None:
    source_scans: dict[str, dict[str, int]] = {}
    original_scanner = source_catalog._iter_signal_bar_groups

    def counted_scanner(selections, **kwargs):
        source = str(Path(selections[0]["source_path"]).resolve())
        item = source_scans.setdefault(
            source, {"variants": len(selections), "rows": 0},
        )
        if item["variants"] != len(selections):
            raise RuntimeError("shared signal scan group changed during staging")
        for row in original_scanner(selections, **kwargs):
            item["rows"] += 1
            yield row

    source_catalog._iter_signal_bar_groups = counted_scanner
    try:
        with tempfile.TemporaryDirectory(prefix="ft443-routed-", dir="/tmp") as temp:
            root = Path(temp)
            stage_started = time.perf_counter()
            catalog_set = _stage_bound_catalogs(root / "catalogs")
            staging_seconds = time.perf_counter() - stage_started
            causal_refs = tuple(
                ref for ref in catalog_set.signal_refs
                if ref.price_basis == "causal_back_adjusted"
            )
            causal_routes = tuple(
                route for route in catalog_set.execution_routes
                if route.signal_ref in causal_refs
            )
            replay_catalogs = CatalogSet(
                catalog_set.refs, causal_refs, causal_routes,
            )
            inputs, execution_inputs, routes, typed = catalog_set_inputs(
                replay_catalogs,
            )
            receipts = {
                ref.product_ref: json.loads(
                    (ref.catalog_dir / "factor_tester_signal_catalog_receipt.json")
                    .read_text(encoding="utf-8")
                )
                for ref in catalog_set.signal_refs
            }
            for ref in typed.signal_refs:
                typed.route_at(
                    ref.product_ref,
                    int(receipts[ref.product_ref]["first_available_ns"]),
                )

            expression = CLOSE.rolling(2).semantics(min_periods=1).mean()
            factor_ref = "factor:v2:" + "c" * 43
            strategies = [
                {
                    "strategy_id": f"Route-{index}",
                    "products": (ref.product_ref,),
                    "factor_bindings": {"signal": expression},
                    "factor_refs": {"signal": factor_ref},
                    "family": ThresholdState(
                        entry=0.0, exit=0.0, side_mode="long_only",
                    ),
                }
                for index, ref in enumerate(typed.signal_refs)
            ]
            replays = {}
            traces = {}
            fills_by_mode = {}
            for factor_mode in ("incremental", "precomputed"):
                replay_started = time.perf_counter()
                result = run_strategy_families_replay(
                    inputs=inputs,
                    strategies=strategies,
                    output_dir=root / f"reports-{factor_mode}",
                    max_bars=1_024,
                    max_total_bars=2_048,
                    batch_minutes=128,
                    inspect_outputs=True,
                    execution_inputs=execution_inputs,
                    execution_routes=routes,
                    factor_mode=factor_mode,
                    execution_plan=sizing_execution_plan(
                        10_000_000, tuple(item["strategy_id"] for item in strategies),
                        factor_mode=factor_mode, start_utc=START_UTC, end_utc=END_UTC,
                    ),
                    bypass_engine_logging=True,
                    trace_path=root / f"{factor_mode}-factors.jsonl",
                    report_outputs=frozenset({"backtest_fills"}),
                )
                replays[factor_mode] = {
                    "result": result,
                    "elapsed_seconds": time.perf_counter() - replay_started,
                }
                traces[factor_mode] = (root / f"{factor_mode}-factors.jsonl").read_text(
                    encoding="utf-8",
                )
                with (root / f"reports-{factor_mode}" / "fills.csv").open(
                    newline="", encoding="utf-8",
                ) as stream:
                    rows = list(csv.DictReader(stream))
                fills_by_mode[factor_mode] = [
                    tuple(row[field] for field in (
                        "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
                    ))
                    for row in rows
                ]

            if traces["precomputed"] != traces["incremental"]:
                raise AssertionError("factor output changed between replay modes")
            if fills_by_mode["precomputed"] != fills_by_mode["incremental"]:
                raise AssertionError("trades changed between replay modes")
            results = {mode: replay["result"] for mode, replay in replays.items()}
            result = results["precomputed"]
            if result["market_inputs_sha256"] != results["incremental"]["market_inputs_sha256"]:
                raise AssertionError("market inputs changed between replay modes")

            signal_ids = {ref.instrument_id for ref in typed.signal_refs}
            execution_ids = {
                row["execution_instrument_id"]
                for row in result["execution_route_provenance"]
            }
            if len(catalog_set.signal_refs) != 4 or len(typed.signal_refs) != 2:
                raise AssertionError("expected four staged series and two causal replay inputs")
            if len(source_scans) != 2:
                raise AssertionError("expected four series over two shared Parquet scans")
            if any(item["variants"] != 2 for item in source_scans.values()):
                raise AssertionError("raw and causal variants did not share each source scan")
            if result["factor_actors"] != 1:
                raise AssertionError("compatible series did not share one FactorActor")
            if result["execution_route_count"] != len(typed.execution_routes):
                raise AssertionError("native route count differs from typed source routes")
            traded_ids = {row[0] for row in fills_by_mode["precomputed"]}
            if not result["orders"] or not traded_ids or not traded_ids <= execution_ids - signal_ids:
                raise AssertionError("fills were missing or targeted a signal instrument")
            if {row["execution_node_id"] for row in result["execution_route_provenance"]} != {"acceptance-node"}:
                raise AssertionError("execution routes lost their selected installation's node")

            print(json.dumps({
                "acceptance_scope": (
                    "real local T/TL MIN1 prices and clocks; diagnostic strategy/account rules"
                ),
                "window_utc": [START_UTC, END_UTC],
                "series": [
                    {
                        "product_ref": ref.product_ref,
                        "price_basis": ref.price_basis,
                        "selected_bars": receipts[ref.product_ref]["selected_count"],
                        "signal_instrument_id": ref.instrument_id,
                        "replayed": ref.price_basis == "causal_back_adjusted",
                    }
                    for ref in catalog_set.signal_refs
                ],
                "shared_source_scans": [
                    {
                        "source": source,
                        "source_bytes": Path(source).stat().st_size,
                        **counts,
                    }
                    for source, counts in sorted(source_scans.items())
                ],
                "physical_contracts": len(typed.refs),
                "route_count": result["execution_route_count"],
                "route_availability_basis": sorted({
                    row["availability_basis"]
                    for row in result["execution_route_provenance"]
                }),
                "execution_instrument_ids": sorted(execution_ids),
                "factor_actors": result["factor_actors"],
                "factor_plan_nodes": result["factor_plan_nodes"],
                "bars": result["bars"],
                "orders": result["orders"],
                "staging_seconds": round(staging_seconds, 3),
                "factor_modes": {
                    mode: {
                        "elapsed_seconds": round(replays[mode]["elapsed_seconds"], 3),
                        "factor_precompute_passes": results[mode]["factor_precompute_passes"],
                        "precomputed_factor_rows": results[mode]["precomputed_factor_rows"],
                        "precomputed_factor_bytes": results[mode]["precomputed_factor_bytes"],
                        "orders": results[mode]["orders"],
                    }
                    for mode in ("incremental", "precomputed")
                },
                "factor_and_fill_parity": True,
                "process_peak_rss_bytes": int(
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
                    * (1024 if sys.platform.startswith("linux") else 1)
                ),
                "cache_state": "OS page cache uncontrolled",
                "temporary_artifacts_removed": True,
            }, sort_keys=True))
    finally:
        source_catalog._iter_signal_bar_groups = original_scanner


if __name__ == "__main__":
    main()
