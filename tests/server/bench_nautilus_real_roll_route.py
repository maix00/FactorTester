"""Bounded point-in-time route replay around a real T contract roll.

This uses actual local T continuous and listed-contract MIN1 prices. LocalCNFutures
does not provide a historical mapping publication clock, so the route is available
from first-bar observation. The strategy, account and fees are diagnostic, not the
original research Job's frozen configuration.
"""

from __future__ import annotations

import csv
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

from sources.LocalCNFutures import nautilus_catalog as source_catalog
from server.services.nautilus_bridge.catalog_staging import _ns
from server.services.nautilus_bridge.replay.run_spec import _catalog_set_inputs
from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
from server.services.nautilus_bridge.strategy_families import ThresholdState
from alpha.factor import ColumnRef as AlphaColumnRef
from tools.data.types import DataColumn
from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.nautilus import CatalogLoadRequest, CatalogStagingRequest


START_UTC = "2024-02-20T07:10:00Z"
END_UTC = "2024-02-21T01:38:00Z"
SIGNAL_PATH = (
    "Product/Futures/ContinuousSeries/_products/"
    "T.CFE::primary_causal_back_adjusted"
)
EXECUTION_PATH = "Product/Futures/CNFutures/_products/T.CFE"
EXPECTED_ROUTES = ("CFFEX|F|T|2403", "CFFEX|F|T|2406")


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


def _request(target_root: Path) -> CatalogLoadRequest:
    bundle = parse_bundle_manifest(
        json.loads((ROOT / "sources/Local/bundle.json").read_text(encoding="utf-8")),
    )
    member = next(
        item for item in bundle.members
        if item.id == "LocalCNFuturesContractMIN1"
    )
    return CatalogLoadRequest(
        source_key=member.id,
        frequency="MIN1",
        bundle_id=bundle.bundle_id,
        bundle_version=bundle.version,
        bundle_fingerprint=bundle_content_fingerprint(bundle),
        member_id=member.id,
        related_members=member.related_members,
        staging_requests=(
            CatalogStagingRequest((SIGNAL_PATH,), role="signal"),
            CatalogStagingRequest((EXECUTION_PATH,), role="execution"),
        ),
        start_utc=START_UTC,
        end_utc=END_UTC,
        start_ns=_ns(START_UTC),
        end_ns=_ns(END_UTC),
        target_root=target_root,
        max_input_bars=256,
        signal_member_id=source_catalog.signal_member_id(),
    )


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ft443-roll-", dir="/tmp") as raw:
        root = Path(raw)
        stage_started = time.perf_counter()
        catalog_set = source_catalog.stage_catalogs(_request(root / "catalogs"))
        staging_seconds = time.perf_counter() - stage_started
        inputs, execution_inputs, routes, typed = _catalog_set_inputs(catalog_set)
        signal_ref = typed.signal_refs[0]
        receipt = json.loads(
            (signal_ref.catalog_dir / "factor_tester_signal_catalog_receipt.json")
            .read_text(encoding="utf-8")
        )
        route_rows = sorted(
            typed.execution_routes,
            key=lambda route: max(route.effective_at_ns, route.observed_at_ns),
        )
        if tuple(route.contract_uid for route in route_rows) != EXPECTED_ROUTES:
            raise RuntimeError(
                "local roll window changed; expected T2403 -> T2406, got "
                + repr(tuple(route.contract_uid for route in route_rows))
            )
        typed.route_at(signal_ref.product_ref, route_rows[0].observed_at_ns)
        selected_after_roll = typed.route_at(
            signal_ref.product_ref, route_rows[1].observed_at_ns,
        )
        if selected_after_roll.contract_uid != EXPECTED_ROUTES[1]:
            raise AssertionError("point-in-time route index did not advance at observation")

        expression = AlphaColumnRef(DataColumn.CLOSE).rolling(2).semantics(
            min_periods=1,
        ).mean()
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
        )
        replay_seconds = time.perf_counter() - replay_started
        with (root / "reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            fills = list(csv.DictReader(stream))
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
        if result["execution_route_count"] != 2 or result["bars"] == 0:
            raise AssertionError(
                "native replay did not consume the two-route signal window: "
                f"routes={result['execution_route_count']} orders={result['orders']} "
                f"bars={result['bars']} factor_mode={result.get('factor_mode')}"
            )

        print(json.dumps({
            "acceptance_scope": (
                "real local T continuous and physical contract prices; diagnostic strategy/account rules"
            ),
            "window_utc": [START_UTC, END_UTC],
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
            "fills": fill_rows,
            "staging_seconds": round(staging_seconds, 3),
            "replay_seconds_including_reports": round(replay_seconds, 3),
            "process_peak_rss_bytes": int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),
            "cache_state": "OS page cache uncontrolled",
            "temporary_artifacts_removed": True,
        }, sort_keys=True))


if __name__ == "__main__":
    main()
