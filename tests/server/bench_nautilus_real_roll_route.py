"""Bounded point-in-time route replay around real T and TL contract rolls.

The benchmark uses local continuous and listed-contract MIN1 prices. LocalCNFutures
does not provide a historical mapping publication clock, so routes are available
from first-bar observation. Strategy/account rules are diagnostic, not copied from
the original research Jobs.
"""

from __future__ import annotations

from collections import Counter
import csv
import gzip
import json
from pathlib import Path
import resource
import sys
import tempfile
import time
from datetime import UTC, datetime

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from alpha.factor import ColumnRef as AlphaColumnRef
from server.services.nautilus_bridge.catalog_staging import _ns
from server.services.nautilus_bridge.replay.routed_catalogs import catalog_set_inputs
from server.services.nautilus_bridge.replay.factor_artifacts import write_factor_manifest
from server.jobs.report_outputs.native_backtest import FACTOR_SERIES_FILE
from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
from server.services.nautilus_bridge.strategy_families import ThresholdState
from sources.LocalCNFutures import nautilus_catalog as source_catalog
from tests.server.strategy_replay_support import sizing_execution_plan
from tools.data.types import DataColumn
from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.nautilus import CatalogLoadRequest, CatalogStagingRequest


ROLL_CASES = (
    {
        "product": "T",
        "start_utc": "2024-02-20T07:10:00Z",
        "end_utc": "2024-02-21T01:38:00Z",
        "routes": ("CFFEX|F|T|2403", "CFFEX|F|T|2406"),
    },
    {
        "product": "TL",
        "start_utc": "2024-02-19T07:10:00Z",
        "end_utc": "2024-02-20T01:38:00Z",
        "routes": ("CFFEX|F|TL|2403", "CFFEX|F|TL|2406"),
    },
)


def _timestamp_ns(value: str) -> int:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    delta = parsed.astimezone(UTC) - datetime(1970, 1, 1, tzinfo=UTC)
    return (
        delta.days * 86_400_000_000_000
        + delta.seconds * 1_000_000_000
        + delta.microseconds * 1_000
    )


def _verify_order_events(path: Path, fills: list[dict]) -> int:
    fields = ("client_order_id", "instrument_id", "last_qty", "last_px", "trade_id")
    expected = Counter(
        (*[row[key] for key in fields], _timestamp_ns(row["ts_event"])) for row in fills
    )
    observed = Counter()
    sequence: dict[str, int] = {}
    count = 0
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            order_id = row["client_order_id"]
            ordinal = int(row["sequence"])
            if ordinal != sequence.get(order_id, -1) + 1:
                raise AssertionError(f"native order event sequence is incomplete for {order_id}")
            sequence[order_id] = ordinal
            count += 1
            if row["type"] == "OrderFilled":
                observed[(*[row[key] for key in fields], int(row["ts_event"]))] += 1
    if expected != observed:
        raise AssertionError("native OrderFilled events differ from the fill ledger")
    return count


def _bundle():
    return parse_bundle_manifest(
        json.loads((ROOT / "sources/Local/bundle.json").read_text(encoding="utf-8")),
    )


def _request(target_root: Path, bundle, case: dict) -> CatalogLoadRequest:
    member = next(
        item for item in bundle.members
        if item.id == "LocalCNFuturesContractMIN1"
    )
    product = case["product"]
    return CatalogLoadRequest(
        source_key=member.id,
        frequency="MIN1",
        bundle_id=bundle.bundle_id,
        bundle_version=bundle.version,
        bundle_fingerprint=bundle_content_fingerprint(bundle),
        member_id=member.id,
        related_members=member.related_members,
        staging_requests=(
            CatalogStagingRequest((
                "Product/Futures/ContinuousSeries/_products/"
                f"{product}.CFE::primary_causal_back_adjusted"
            ,), role="signal"),
            CatalogStagingRequest((
                f"Product/Futures/CNFutures/_products/{product}.CFE"
            ,), role="execution"),
        ),
        start_utc=case["start_utc"],
        end_utc=case["end_utc"],
        start_ns=_ns(case["start_utc"]),
        end_ns=_ns(case["end_utc"]),
        target_root=target_root,
        max_input_bars=256,
        signal_member_id=source_catalog.signal_member_id(),
    )


def _run_case(bundle, case: dict) -> dict:
    temporary_root = None
    with tempfile.TemporaryDirectory(prefix="ft443-roll-", dir="/tmp") as raw:
        root = Path(raw)
        temporary_root = root
        stage_started = time.perf_counter()
        catalog_set = source_catalog.stage_catalogs(
            _request(root / "catalogs", bundle, case),
        )
        staging_seconds = time.perf_counter() - stage_started
        inputs, execution_inputs, routes, typed = catalog_set_inputs(catalog_set)
        signal_ref = typed.signal_refs[0]
        receipt = json.loads(
            (signal_ref.catalog_dir / "factor_tester_signal_catalog_receipt.json")
            .read_text(encoding="utf-8")
        )
        route_rows = sorted(
            typed.execution_routes,
            key=lambda route: max(route.effective_at_ns, route.observed_at_ns),
        )
        expected_routes = tuple(case["routes"])
        actual_routes = tuple(route.contract_uid for route in route_rows)
        if actual_routes != expected_routes:
            raise RuntimeError(
                f"{case['product']} roll window changed: expected {expected_routes!r}, "
                f"got {actual_routes!r}"
            )
        typed.route_at(signal_ref.product_ref, route_rows[0].observed_at_ns)
        selected_after_roll = typed.route_at(
            signal_ref.product_ref, route_rows[1].observed_at_ns,
        )
        if selected_after_roll.contract_uid != expected_routes[1]:
            raise AssertionError("point-in-time route index did not advance at observation")

        expression = AlphaColumnRef(DataColumn.CLOSE).rolling(2).semantics(
            min_periods=1,
        ).mean()
        factor_dir = root / "factor"
        factor_dir.mkdir()
        replay_started = time.perf_counter()
        result = run_strategy_families_replay(
            inputs=inputs,
            strategies=[{
                "strategy_id": "Roll-Route",
                "products": (signal_ref.product_ref,),
                "factor_bindings": {"signal": expression},
                "factor_refs": {"signal": "factor:v2:" + "c" * 43},
                "family": ThresholdState(
                    entry=0.0, exit=0.0, side_mode="long_only",
                ),
            }],
            output_dir=root / "reports",
            max_bars=64,
            max_total_bars=256,
            batch_minutes=4,
            execution_inputs=execution_inputs,
            execution_routes=routes,
            execution_plan=sizing_execution_plan(
                10_000_000,
                ("Roll-Route",),
                factor_mode="incremental",
                data_source_ref="bundle:" + bundle.bundle_id,
                source_version="sha256:" + bundle_content_fingerprint(bundle),
                start_utc=case["start_utc"],
                end_utc=case["end_utc"],
            ),
            report_outputs=frozenset({"backtest_fills", "backtest_order_events", "backtest_market_bars"}),
            trace_path=factor_dir / FACTOR_SERIES_FILE, trace_max_bytes=32 * 1024 * 1024,
        )
        replay_seconds = time.perf_counter() - replay_started
        layout = result["factor_layout"]
        write_factor_manifest(factor_dir, layout)
        assert layout["market_inputs_sha256"] == result["market_inputs_sha256"]
        slot = layout["strategy_outputs"]["Roll-Route"]["roles"]["signal"]["slot"]
        publication_counts = Counter()
        by_availability = sorted(layout["execution_routes"], key=lambda item: int(item["available_at_ns"]))
        previous = -1
        with gzip.open(factor_dir / FACTOR_SERIES_FILE, "rt") as trace:
            for line in trace:
                row = json.loads(line)
                asof = row["available_at_ns"]
                assert asof >= previous
                previous = asof
                if row["freshness"][slot] != 1 or row["values"][slot] is None:
                    continue
                route = next((item for item in reversed(by_availability)
                              if int(item["available_at_ns"]) <= asof), None)
                if route is not None:
                    source_route = typed.route_at(signal_ref.product_ref, asof)
                    contract = source_route.contract_uid.split("|")
                    assert route["instrument_id"] == f"{contract[2]}{contract[3]}.{contract[0]}"
                    publication_counts[route["instrument_id"]] += 1
        assert len(publication_counts) == len(case["routes"])
        with (root / "reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            fills = list(csv.DictReader(stream))
        event_count = _verify_order_events(root / "reports" / "order_events.csv", fills)
        manifest = json.loads((root / "reports" / "market_bars_manifest.json").read_text())
        assert manifest["market_inputs_sha256"] == result["market_inputs_sha256"]
        available = {}
        for item in manifest["series"]:
            with gzip.open(root / "reports" / item["artifact"], "rt", newline="") as stream:
                available[item["instrument_id"]] = {int(row["ts_init"]) for row in csv.DictReader(stream)}
            assert len(available[item["instrument_id"]]) == item["count"]
        assert all(_timestamp_ns(fill["ts_event"]) in available[fill["instrument_id"]] for fill in fills)
        fill_rows = [
            {
                "instrument_id": str(row["instrument_id"]),
                "order_side": str(row["order_side"]),
                "last_qty": str(row["last_qty"]),
                "last_px": str(row["last_px"]),
                "ts_event_ns": _timestamp_ns(row["ts_event"]),
                "commission": str(row["commission"]),
            }
            for row in fills
        ]
        if (
            result["execution_route_count"] != 2
            or result["bars"] == 0
            or result["orders"] < 3
            or len(fill_rows) < 3
            or result["factor_actors"] != 1
            or result["python_factor_bar_callbacks"] != 0
            or result["factor_mode"] != "incremental"
        ):
            raise AssertionError(
                f"{case['product']} replay produced no complete roll execution: "
                f"routes={result['execution_route_count']} orders={result['orders']} "
                f"fills={len(fill_rows)} bars={result['bars']} "
                f"factor_actors={result['factor_actors']} "
                f"python_callbacks={result['python_factor_bar_callbacks']} "
                f"factor_mode={result['factor_mode']}"
            )
        old_contract = f"{case['product']}{expected_routes[0].rsplit('|', 1)[1]}.CFFEX"
        new_contract = f"{case['product']}{expected_routes[1].rsplit('|', 1)[1]}.CFFEX"
        old_close = next(
            (index for index, fill in enumerate(fill_rows)
             if fill["instrument_id"] == old_contract and fill["order_side"] == "SELL"),
            None,
        )
        new_open = next(
            (index for index, fill in enumerate(fill_rows)
             if fill["instrument_id"] == new_contract and fill["order_side"] == "BUY"),
            None,
        )
        if old_close is None or new_open is None or old_close >= new_open:
            raise AssertionError(
                f"{case['product']} replay must close {old_contract} before "
                f"opening {new_contract} at the roll"
            )
        report = {
            "product": case["product"],
            "window_utc": [case["start_utc"], case["end_utc"]],
            "selected_signal_bars": receipt["selected_count"],
            "route_observations": [
                {
                    "contract_uid": route.contract_uid,
                    "effective_at_ns": route.effective_at_ns,
                    "observed_at_ns": route.observed_at_ns,
                    "mapping_ref": route.mapping_ref,
                }
                for route in route_rows
            ],
            "physical_contracts": len(typed.refs),
            "replay_bars": result["bars"],
            "native_orders": result["orders"],
            "native_order_events": event_count,
            "market_chart_bars": sum(map(len, available.values())),
            "routed_signal_publications": dict(publication_counts),
            "factor_actors": result["factor_actors"],
            "python_factor_bar_callbacks": result["python_factor_bar_callbacks"],
            "factor_mode": result["factor_mode"],
            "fills": fill_rows,
            "staging_seconds": round(staging_seconds, 3),
            "replay_seconds_including_reports": round(replay_seconds, 3),
        }
    report["temporary_artifacts_removed"] = not temporary_root.exists()
    return report


def main() -> None:
    bundle = _bundle()
    cases = [_run_case(bundle, case) for case in ROLL_CASES]
    print(json.dumps({
        "acceptance_scope": (
            "real local T and TL continuous/physical prices; diagnostic strategy/account rules"
        ),
        "factor_mode": "incremental Rust",
        "cache_state": "OS page cache uncontrolled",
        "process_peak_rss_bytes": int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),
        "cases": cases,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
