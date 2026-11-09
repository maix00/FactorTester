"""Full-history T/TL policy replay acceptance through the Rust bridge.

Stages real LocalCNFutures causal continuous-series MIN1 Bars and their
source-routed listed contracts. Runs native position, allocation,
rebalance-trigger and screening policies, comparing event-incremental and
bridge-precomputed execution. Account, fee and strategy signal are diagnostic;
this is not a reproduction of historical T/TL Job returns.

Artifacts are isolated under /tmp and removed on exit.
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import resource
import shutil
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sources.LocalCNFutures import nautilus_catalog as source_catalog
from server.services.nautilus_bridge.catalog_staging import _ns
from server.services.nautilus_bridge.config import (
    compile_frozen_execution_plan,
    freeze_instrument_execution_policy,
)
from server.services.nautilus_bridge.strategy_backtest import (
    _catalog_set_inputs,
    run_strategy_families_replay,
)
from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup
from server.services.nautilus_bridge.catalog_staging import build_run_spec_session_calendar
from tools.factors.host.columns import CLOSE_RAW
from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.nautilus import CatalogLoadRequest, CatalogStagingRequest

START_UTC = "2024-01-01T00:00:00Z"
END_UTC = "2026-05-28T00:00:00Z"
SIGNAL_PATHS = (
    "Product/Futures/ContinuousSeries/_products/T.CFE::primary_causal_back_adjusted",
    "Product/Futures/ContinuousSeries/_products/TL.CFE::primary_causal_back_adjusted",
)
PRODUCT_PATHS = (
    "Product/Futures/CNFutures/_products/T.CFE",
    "Product/Futures/CNFutures/_products/TL.CFE",
)
MAX_STAGE_BARS = 2_000_000
MAX_REPLAY_BARS = 2_000_000
MAX_ARTIFACT_BYTES = 512 * 1024 * 1024


def _request(target_root: Path) -> CatalogLoadRequest:
    manifest = json.loads((ROOT / "sources/Local/bundle.json").read_text(encoding="utf-8"))
    bundle = parse_bundle_manifest(manifest)
    member = next(item for item in bundle.members if item.id == "LocalCNFuturesContractMIN1")
    return CatalogLoadRequest(
        source_key=member.id,
        frequency="MIN1",
        bundle_id=bundle.bundle_id,
        bundle_version=bundle.version,
        bundle_fingerprint=bundle_content_fingerprint(bundle),
        member_id=member.id,
        related_members=member.related_members,
        staging_requests=(
            CatalogStagingRequest(SIGNAL_PATHS, role="signal"),
            CatalogStagingRequest(PRODUCT_PATHS, role="execution"),
        ),
        start_utc=START_UTC,
        end_utc=END_UTC,
        start_ns=_ns(START_UTC),
        end_ns=_ns(END_UTC),
        target_root=target_root,
        max_input_bars=MAX_STAGE_BARS,
        signal_member_id=source_catalog.signal_member_id(),
    )


def _first_signal_closes(inputs: dict, typed) -> dict[str, float]:
    from nautilus_trader.persistence import ParquetDataCatalog

    result = {}
    for ref in typed.signal_refs:
        catalog = ParquetDataCatalog(str(ref.catalog_dir))
        receipt = json.loads(
            (Path(ref.catalog_dir) / "factor_tester_signal_catalog_receipt.json")
            .read_text(encoding="utf-8"),
        )
        first = int(receipt["first_available_ns"])
        bars = catalog.query_bars(
            identifiers=[str(receipt["bar_type"])],
            start=max(0, first - 1), end=first + 1,
        )
        if len(bars) != 1:
            raise AssertionError(
                f"expected one first signal Bar for {ref.product_ref}, got {len(bars)}"
            )
        result[str(ref.product_ref)] = float(bars[0].close)
        del bars, catalog
    if set(result) != set(map(str, inputs)) or len(result) != 2:
        raise AssertionError("screen thresholds need first prices for T and TL")
    return result


def _strategies(products: tuple[str, ...], screen_prices: dict[str, float]) -> list[dict]:
    # The selected Bundle streams are already causally adjusted. Bind the
    # source column directly so this acceptance does not apply a second roll
    # adjustment on top of the source-owned series.
    signal = CLOSE_RAW.rolling(2).semantics(min_periods=1).mean()
    sizing = CLOSE_RAW
    signal_ref = "factor:v2:" + "a" * 43
    sizing_ref = "factor:v2:" + "b" * 43
    result = []
    positions = (
        "rebalance_to_target",
        "buy_and_hold",
        "incremental_buy_and_hold_fixed_leverage",
    )
    allocations = (
        ("equal_notional", None, "equal_notional"),
        ("inverse_volatility", None, "equal_notional"),
        ("equal_margin", None, "equal_notional"),
        ("factor_sizing", "proportional", "equal_notional"),
        ("factor_sizing", "inverse", "equal_notional"),
    )
    for position in positions:
        for allocation, transform, volatility_warmup in allocations:
            strategy_id = f"{position}-{allocation}-{transform or 'default'}"
            bindings = {"signal": signal}
            refs = {"signal": signal_ref}
            if allocation == "factor_sizing":
                bindings["sizing"] = sizing
                refs["sizing"] = sizing_ref
            result.append({
                "strategy_id": strategy_id,
                "products": products,
                "factor_bindings": bindings,
                "factor_refs": refs,
                "family": CrossSectionalGroup(
                    2, 1,
                    position_policy=position,
                    allocation_policy=allocation,
                    sizing_transform=transform or "proportional",
                    volatility_lookback=20,
                    volatility_warmup=volatility_warmup,
                ),
            })
        result.append({
            "strategy_id": f"{position}-equal_notional-membership_change",
            "products": products,
            "factor_bindings": {"signal": signal},
            "factor_refs": {"signal": signal_ref},
            "family": CrossSectionalGroup(
                2, 1,
                position_policy=position,
                allocation_policy="equal_notional",
                rebalance_trigger="membership_change",
            ),
        })
    low, high = sorted(screen_prices.values())
    if not (0.0 < low < high):
        raise AssertionError(
            f"T/TL screen reference prices must be positive and distinct: {screen_prices}"
        )
    midpoint = low + (high - low) / 2.0
    for position in positions:
        for rule, lower, upper in (
            ("gte", midpoint, 0.0),
            ("lte", 0.0, midpoint),
            ("between", midpoint, high),
        ):
            result.append({
                "strategy_id": f"{position}-screen-{rule}",
                "products": products,
                "factor_bindings": {"signal": signal, "screen": CLOSE_RAW},
                "factor_refs": {
                    "signal": signal_ref,
                    "screen": "factor:v2:" + "c" * 43,
                },
                "family": CrossSectionalGroup(
                    2, 1,
                    screen_rule=rule,
                    screen_lower=lower,
                    screen_upper=upper,
                    position_policy=position,
                ),
            })
    for position in positions:
        result.append({
            "strategy_id": f"{position}-inverse_volatility-error_warmup",
            "products": products,
            "factor_bindings": {"signal": signal},
            "factor_refs": {"signal": signal_ref},
            "family": CrossSectionalGroup(
                2, 1,
                position_policy=position,
                allocation_policy="inverse_volatility",
                volatility_lookback=20,
                volatility_warmup="error",
            ),
        })
    return result


def _execution_plan(strategy_ids: tuple[str, ...], mode: str):
    # Size positions so the source instrument's own Nautilus max_quantity=50
    # remains the active native risk rule, rather than manufacturing rejects.
    capital = "10000000"
    settings = {
        "factor_mode": mode,
        "signal_schedule": {
            "frequency": "1d", "basepoint": "last", "scope_anchor": "end",
            "daily_basepoint": None, "end_session_skip": False,
        },
        "factor_warmup": {"mode": "disabled", "diagnostic_only": True},
        "data_source_ref": "local:LocalCNFutures:T-TL-policy-acceptance",
        "source_version": "sha256:" + "1" * 64,
        "product_scope_refs": ["product-group:T-TL"],
        "instrument_execution_policy": freeze_instrument_execution_policy(
            preset="basic",
        ).manifest(),
        "start_utc": START_UTC,
        "end_utc": END_UTC,
        "bar_end_timestamps": True,
        "execution_price_basis": "open",
        "execution_timing": "next_bar_open",
        "fee_mode": "zero",
        "initial_capital_major": capital,
        "base_currency": "CNY",
        "account_model": "one_account_per_venue",
        "execution_model": "one_backtest_engine_per_run",
        "shared_market_data": True,
        "venues": [{
            "name": "CFFEX", "account_type": "MARGIN", "oms_type": "HEDGING",
            "starting_balances": [f"{capital} CNY"], "base_currency": "CNY",
        }],
        "strategy_venue_bindings": [{
            "strategy_id": strategy_id,
            "venue_ids": ["CFFEX"],
            "product_scope_refs": ["product-group:T-TL"],
        } for strategy_id in strategy_ids],
    }
    return compile_frozen_execution_plan(
        settings,
        feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )


def _file_rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    with path.open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def _semantic_rows(rows: list[dict[str, str]]) -> list[tuple[tuple[str, str], ...]]:
    volatile = {
        "event_id", "init_id", "order_id", "client_order_id", "venue_order_id",
    }
    return sorted(
        tuple(sorted((key, value) for key, value in row.items() if key not in volatile))
        for row in rows
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dir_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def _peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value * (1024 if sys.platform.startswith("linux") else 1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit-cases", type=int, default=60)
    parser.add_argument("--case-offset", type=int, default=0)
    args = parser.parse_args()
    if not 1 <= args.limit_cases <= 60:
        parser.error("--limit-cases must be in 1..60")
    if not 0 <= args.case_offset < 60:
        parser.error("--case-offset must be in 0..59")
    output: dict[str, object] = {}
    with tempfile.TemporaryDirectory(prefix="nautilus-443-tt-policy-", dir="/tmp") as raw:
        root = Path(raw)
        started = time.perf_counter()
        catalogs = source_catalog.stage_catalogs(_request(root / "catalogs"))
        stage_seconds = time.perf_counter() - started
        inputs, execution_inputs, routes, typed = _catalog_set_inputs(catalogs)
        products = tuple(sorted(inputs))
        if len(products) != 2 or len(typed.signal_refs) != 2:
            raise AssertionError(f"expected T and TL signals, got {products!r}")
        for ref in typed.signal_refs:
            receipt = json.loads(
                (Path(ref.catalog_dir) / "factor_tester_signal_catalog_receipt.json")
                .read_text(encoding="utf-8"),
            )
            typed.route_at(ref.product_ref, int(receipt["first_available_ns"]))
        screen_reference_prices = _first_signal_closes(inputs, typed)
        policy_definitions = _strategies(products, screen_reference_prices)
        ids = tuple(item["strategy_id"] for item in policy_definitions)
        if len(policy_definitions) != 30 or len(set(ids)) != len(ids):
            raise AssertionError("policy matrix must cover 30 unique strategy configurations")
        strategy_cases = [
            {
                **item,
                "strategy_id": f"{item['strategy_id']}-group-{group_index}",
                "family": replace(item["family"], group_index=group_index),
            }
            for item in policy_definitions
            for group_index in (1, 2)
        ]
        strategy_cases = strategy_cases[
            args.case_offset:args.case_offset + args.limit_cases
        ]
        if not strategy_cases:
            parser.error("case offset is past the available policy matrix")
        calendar = build_run_spec_session_calendar(catalogs=catalogs)
        staged_bytes = _dir_bytes(root / "catalogs")
        if staged_bytes > MAX_ARTIFACT_BYTES:
            raise RuntimeError(f"staged replay catalogs exceed {MAX_ARTIFACT_BYTES} bytes")
        modes = {mode: {
            "runs": 0, "bars": 0, "orders": 0, "fills": 0,
            "factor_precompute_passes": 0, "precomputed_factor_rows_max": 0,
            "precomputed_factor_bytes_max": 0, "elapsed_seconds": 0.0,
        } for mode in ("incremental", "precomputed")}
        case_summaries = []
        total_replay_seconds = 0.0
        peak_artifact_bytes = staged_bytes
        for index, strategy in enumerate(strategy_cases):
            per_mode = {}
            for mode in ("incremental", "precomputed"):
                stem = f"case-{index:02d}-{mode}"
                report_dir = root / f"reports-{stem}"
                trace_path = root / f"{stem}-factors.jsonl"
                replay_started = time.perf_counter()
                result = run_strategy_families_replay(
                    inputs=inputs,
                    strategies=[strategy],
                    output_dir=report_dir,
                    max_bars=MAX_REPLAY_BARS,
                    max_total_bars=MAX_REPLAY_BARS,
                    execution_plan=_execution_plan((strategy["strategy_id"],), mode),
                    session_calendar=calendar,
                    batch_minutes=2_048,
                    inspect_outputs=True,
                    execution_inputs=execution_inputs,
                    execution_routes=routes,
                    factor_mode=mode,
                    trace_path=trace_path,
                    query_memory_limit_bytes=256 * 1024 * 1024,
                )
                elapsed = time.perf_counter() - replay_started
                total_replay_seconds += elapsed
                orders = _file_rows(report_dir / "orders.csv")
                fills = _file_rows(report_dir / "fills.csv")
                allows_empty_group = strategy["family"].screen_rule != "disabled"
                if (not allows_empty_group) and (not orders or not fills):
                    raise AssertionError(
                        f"{strategy['strategy_id']} {mode} produced no actual orders or fills"
                    )
                if bool(orders) != bool(fills):
                    raise AssertionError(
                        f"{strategy['strategy_id']} {mode} orders and fills disagree on an empty result"
                    )
                expected_group = strategy["family"].group_index
                fill_ids = {str(row.get("instrument_id", "")) for row in fills}
                has_expected_group_fill = (
                    strategy["family"].screen_rule != "disabled"
                    or any(
                        instrument_id.startswith("TL") if expected_group == 2
                        else instrument_id.startswith("T")
                        and not instrument_id.startswith("TL")
                        for instrument_id in fill_ids
                    )
                )
                if not has_expected_group_fill:
                    raise AssertionError(
                        f"{strategy['strategy_id']} {mode} did not fill its selected T/TL group"
                    )
                if any(str(row.get("status", "")).upper() == "DENIED" for row in orders):
                    raise AssertionError(
                        f"{strategy['strategy_id']} {mode} produced risk-denied orders"
                    )
                if result["factor_actors"] != 1 or result["python_factor_bar_callbacks"] != 0:
                    raise AssertionError(f"{mode} left the shared Rust factor path")
                if mode == "precomputed":
                    if result["factor_precompute_passes"] != 1:
                        raise AssertionError("bridge precomputation did not run exactly once")
                    if result["precomputed_factor_rows"] <= 0:
                        raise AssertionError("bridge precomputation stored no factor rows")
                    if result["precomputed_factor_bytes"] > result["precomputed_factor_byte_budget"]:
                        raise AssertionError("bridge precomputation exceeded its byte budget")
                elif result["factor_precompute_passes"] != 0:
                    raise AssertionError("incremental mode unexpectedly precomputed factors")
                strategy_publications = result["strategy_publications"]
                if len(strategy_publications) != 1 or strategy_publications[0] <= 0:
                    raise AssertionError("policy consumer received no daily publications")
                mode_summary = {
                    "bars": result["bars"],
                    "orders": len(orders),
                    "fills": len(fills),
                    "risk_denied_orders": 0,
                    "route_count": result["execution_route_count"],
                    "strategy_publications": strategy_publications[0],
                    "factor_plan_nodes": result["factor_plan_nodes"],
                    "factor_precompute_passes": result["factor_precompute_passes"],
                    "precomputed_factor_rows": result["precomputed_factor_rows"],
                    "precomputed_factor_bytes": result["precomputed_factor_bytes"],
                    "factor_trace_sha256": _sha256_file(trace_path),
                    "orders_semantics": _semantic_rows(orders),
                    "fills_semantics": _semantic_rows(fills),
                    "execution_instrument_ids": sorted({
                        row.get("instrument_id", "") for row in fills
                    }),
                    "elapsed_seconds": round(elapsed, 3),
                    "report_bytes": _dir_bytes(report_dir),
                }
                artifact_bytes = _dir_bytes(root)
                peak_artifact_bytes = max(peak_artifact_bytes, artifact_bytes)
                if artifact_bytes > MAX_ARTIFACT_BYTES:
                    raise RuntimeError(
                        f"temporary acceptance artifacts exceed {MAX_ARTIFACT_BYTES} bytes"
                    )
                per_mode[mode] = mode_summary
                aggregate = modes[mode]
                aggregate["runs"] += 1
                aggregate["bars"] += result["bars"]
                aggregate["orders"] += len(orders)
                aggregate["fills"] += len(fills)
                aggregate["factor_precompute_passes"] += result["factor_precompute_passes"]
                aggregate["precomputed_factor_rows_max"] = max(
                    aggregate["precomputed_factor_rows_max"],
                    result["precomputed_factor_rows"],
                )
                aggregate["precomputed_factor_bytes_max"] = max(
                    aggregate["precomputed_factor_bytes_max"],
                    result["precomputed_factor_bytes"],
                )
                aggregate["elapsed_seconds"] += elapsed
                del orders, fills
                shutil.rmtree(report_dir)
                trace_path.unlink()
            for field in ("factor_trace_sha256", "orders_semantics", "fills_semantics"):
                if per_mode["incremental"][field] != per_mode["precomputed"][field]:
                    raise AssertionError(
                        f"{strategy['strategy_id']} {field} differ across execution modes"
                    )
            case_summaries.append({
                "strategy_id": strategy["strategy_id"],
                "position_policy": strategy["family"].position_policy,
                "rebalance_trigger": strategy["family"].rebalance_trigger,
                "allocation_policy": strategy["family"].allocation_policy,
                "screen_rule": strategy["family"].screen_rule,
                "screen_lower": strategy["family"].screen_lower,
                "screen_upper": strategy["family"].screen_upper,
                "group_index": strategy["family"].group_index,
                "sizing_transform": strategy["family"].sizing_transform,
                "volatility_warmup": strategy["family"].volatility_warmup,
                "factor_trace_order_fill_parity": True,
                "execution_modes": {
                    mode: {key: value for key, value in summary.items()
                           if key not in {"orders_semantics", "fills_semantics"}}
                    for mode, summary in per_mode.items()
                },
            })
        screened_orders: dict[tuple[str, str], int] = {}
        for case in case_summaries:
            if case["screen_rule"] == "disabled":
                continue
            key = (case["position_policy"], case["screen_rule"])
            screened_orders[key] = screened_orders.get(key, 0) + sum(
                int(summary["orders"])
                for summary in case["execution_modes"].values()
            )
        if (
            args.case_offset == 0 and args.limit_cases == 60
            and (len(screened_orders) != 9
                 or any(count <= 0 for count in screened_orders.values()))
        ):
            raise AssertionError(
                f"real T/TL screening policies did not produce expected trade cases: {screened_orders}"
            )
        all_routes = {route.contract_uid for route in typed.execution_routes}
        signal_ids = {ref.instrument_id for ref in typed.signal_refs}
        physical_ids = {
            json.loads((Path(ref.catalog_dir) / "factor_tester_catalog_receipt.json")
                       .read_text(encoding="utf-8"))["instrument_id"]
            for ref in typed.refs
        }
        execution_ids = {
            instrument_id
            for case in case_summaries
            for mode_summary in case["execution_modes"].values()
            for instrument_id in mode_summary["execution_instrument_ids"]
        }
        if (not execution_ids or "" in execution_ids
                or not execution_ids <= physical_ids):
            raise AssertionError("fills did not target only the frozen physical contracts")
        output = {
            "acceptance_scope": "full available LocalCNFutures T/TL causal MIN1 history; real listed contracts; diagnostic account/fees/factor; native Rust strategy and Nautilus matching",
            "window_utc": [START_UTC, END_UTC],
            "continuous_products": [
                {"series_ref": ref.series_ref, "bars": json.loads(
                    (Path(ref.catalog_dir) / "factor_tester_signal_catalog_receipt.json")
                    .read_text(encoding="utf-8"),
                )["selected_count"]}
                for ref in typed.signal_refs
            ],
            "screen_reference_prices": screen_reference_prices,
            "physical_contracts": len(typed.refs),
            "routed_contract_uids": sorted(all_routes),
            "strategy_policy_cases": case_summaries,
            "screening_policy_cases_with_orders": len(screened_orders),
            "case_offset": args.case_offset,
            "cases_executed": len(strategy_cases),
            "factor_modes": {
                mode: {
                    **summary,
                    "elapsed_seconds": round(summary["elapsed_seconds"], 3),
                }
                for mode, summary in modes.items()
            },
            "factor_trace_order_fill_parity": all(
                case["factor_trace_order_fill_parity"] for case in case_summaries
            ),
            "execution_ids_are_physical": execution_ids <= physical_ids
                and execution_ids.isdisjoint(signal_ids),
            "staging_seconds": round(stage_seconds, 3),
            "replay_seconds_total": round(total_replay_seconds, 3),
            "staged_catalog_bytes": staged_bytes,
            "temporary_artifact_bytes_peak": peak_artifact_bytes,
            "process_peak_rss_bytes": _peak_rss_bytes(),
            "temporary_artifacts_removed": True,
            "cache_state": "OS page cache uncontrolled",
        }
    print(json.dumps(output, sort_keys=True))

if __name__ == "__main__":
    main()
