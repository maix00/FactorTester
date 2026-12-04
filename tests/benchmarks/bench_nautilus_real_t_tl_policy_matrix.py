"""Full-history T/TL policy replay acceptance through the Rust bridge.

Stages real LocalCNFutures causal continuous-series MIN1 Bars and their
source-routed listed contracts. Runs native position, allocation,
rebalance-trigger, screening and threshold-quantile policies, comparing
event-incremental and bridge-precomputed execution. An independent oracle
checks threshold targets against physical-contract orders and fills. Account,
fee and strategy signal are diagnostic; this is not a reproduction of
historical T/TL Job returns.

Artifacts are isolated under /tmp and removed on exit.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import multiprocessing
import os
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.services.nautilus_bridge.catalog_staging import (
    _ns,
    build_run_spec_session_calendar,
)
from server.services.nautilus_bridge.config import (
    compile_frozen_execution_plan,
    freeze_instrument_execution_policy,
)
from server.services.nautilus_bridge.replay.routed_catalogs import catalog_set_inputs
from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
from server.services.nautilus_bridge.strategy_families import (
    CrossSectionalGroup,
    ThresholdState,
)
from sources.LocalCNFutures import nautilus_catalog as source_catalog
from tests.server.strategy_policy_oracles import (
    assert_threshold_orders_follow_oracle,
    threshold_target_oracle,
)
from tools.factors.adapters.alpha.columns import CLOSE_RAW
from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.nautilus import CatalogLoadRequest, CatalogSet, CatalogStagingRequest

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


def _request(
    target_root: Path,
    *,
    start_utc: str = START_UTC,
    end_utc: str = END_UTC,
) -> CatalogLoadRequest:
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
        start_utc=start_utc,
        end_utc=end_utc,
        start_ns=_ns(start_utc),
        end_ns=_ns(end_utc),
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
    half_gap = (high - low) / 2.0
    midpoint = low + half_gap
    for position in positions:
        for rule, lower, upper in (
            ("gte", midpoint, 0.0),
            ("lte", 0.0, midpoint),
            # Center the bounded test interval on the higher reference
            # price so the first daily signal has room to move either way.
            ("between", midpoint, high + half_gap),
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


def _threshold_strategy(products: tuple[str, ...]) -> dict:
    """Add the native threshold policy to the same real-history acceptance."""
    from tools.factors.adapters.alpha.columns import OPEN_RAW

    close = CLOSE_RAW
    open_ = OPEN_RAW
    entry = close / close.shift(1) - 1
    exit_ = open_ / open_.shift(1) - 1
    return {
        "strategy_id": "threshold-cross-section-quantile-long-short",
        "products": products,
        "factor_bindings": {"signal": entry, "entry": entry, "exit": exit_},
        "factor_refs": {
            "signal": "factor:v2:" + "d" * 43,
            "entry": "factor:v2:" + "e" * 43,
            "exit": "factor:v2:" + "f" * 43,
        },
        "family": ThresholdState(
            entry=0.0,
            exit=0.0,
            side_mode="long_short",
            threshold_mode="cross_section_quantile",
            quantile_entry=0.8,
            quantile_exit=0.6,
        ),
    }


def _instrument_products(catalogs, routes) -> dict[str, str]:
    """Map exact physical execution instruments back to frozen signal refs."""
    products_by_contract: dict[str, set[str]] = {}
    for route in routes:
        identity = route["identity"]
        contract_uid = str(identity["execution_contract_uid"])
        products_by_contract.setdefault(contract_uid, set()).add(
            str(route["product_ref"]),
        )
    result: dict[str, str] = {}
    for ref in catalogs.refs:
        products = products_by_contract.get(str(ref.contract_uid), set())
        if not products:
            continue
        if len(products) != 1:
            raise AssertionError(
                f"physical contract maps to multiple signal products: {ref.contract_uid}"
            )
        receipt = json.loads(
            (Path(ref.catalog_dir) / "factor_tester_catalog_receipt.json")
            .read_text(encoding="utf-8"),
        )
        instrument_id = str(receipt.get("instrument_id") or "")
        if not instrument_id:
            raise AssertionError(
                f"physical contract has no Nautilus instrument identity: {ref.contract_uid}"
            )
        product = next(iter(products))
        previous = result.setdefault(instrument_id, product)
        if previous != product:
            raise AssertionError(
                f"Nautilus instrument maps to multiple signal products: {instrument_id}"
            )
    return result


def _execution_plan(
    strategy_ids: tuple[str, ...],
    mode: str,
    *,
    start_utc: str = START_UTC,
    end_utc: str = END_UTC,
    historical_fee_ref: str | None = None,
):
    # Size positions so the source instrument's own Nautilus max_quantity=50
    # remains the active native risk rule, rather than manufacturing rejects.
    capital = "10000000"
    fee_model = (
        {"type": "historical_schedule", "schedule_ref": historical_fee_ref}
        if historical_fee_ref else {"type": "zero"}
    )
    capabilities = {"native_bar_open_market_orders"}
    if historical_fee_ref:
        capabilities.add("historical_fee_schedule")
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
        "start_utc": start_utc,
        "end_utc": end_utc,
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
            "native_config": {"fee_model": fee_model},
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
        adapter_capabilities=frozenset(capabilities),
    )


_VOLATILE_LEDGER_FIELDS = {
    "event_id", "init_id", "order_id", "client_order_id", "venue_order_id",
}


def _semantic_digest_row(digest, row, *, order_sequence=None) -> None:
    semantic_row = [
        (key, value) for key, value in row.items()
        if key not in _VOLATILE_LEDGER_FIELDS
    ]
    if order_sequence is not None:
        semantic_row.append(("order_sequence", str(order_sequence)))
    digest.update(json.dumps(
        semantic_row, ensure_ascii=False, separators=(",", ":"),
    ).encode("utf-8"))
    digest.update(b"\n")


def _summarize_ledgers(order_path: Path, fill_path: Path) -> tuple[dict, dict]:
    """Hash matching semantic rows in order without retaining full histories."""
    order_digest = hashlib.sha256()
    fill_digest = hashlib.sha256()
    order_count = 0
    fill_count = 0
    denied_orders = 0
    instrument_ids: set[str] = set()
    with _open_csv(order_path) as order_stream, _open_csv(fill_path) as fill_stream:
        orders = csv.DictReader(order_stream)
        fills = csv.DictReader(fill_stream)
        next_fill = next(fills, None)
        for order_count, order in enumerate(orders, start=1):
            if order.get("status", "").upper() == "DENIED":
                denied_orders += 1
            _semantic_digest_row(order_digest, order)
            order_id = order["client_order_id"]
            while next_fill is not None and next_fill["client_order_id"] == order_id:
                fill_count += 1
                instrument_id = next_fill.get("instrument_id")
                if instrument_id:
                    instrument_ids.add(instrument_id)
                _semantic_digest_row(
                    fill_digest, next_fill, order_sequence=order_count - 1,
                )
                next_fill = next(fills, None)
        if next_fill is not None:
            raise AssertionError(
                "fill ledger contains an order reference absent from or out of order "
                "with the order ledger"
            )
    return (
        {
            "rows": order_count,
            "semantic_sha256": order_digest.hexdigest(),
            "denied_orders": denied_orders,
        },
        {
            "rows": fill_count,
            "semantic_sha256": fill_digest.hexdigest(),
            "execution_instrument_ids": sorted(instrument_ids),
        },
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _open_csv(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, mode="rt", newline="", encoding="utf-8")
    return path.open(newline="", encoding="utf-8")


def _verify_report_artifacts(
    directory: Path, expected: set[str], *, include_turnover: bool = False,
) -> dict[str, Path]:
    receipt = json.loads((directory / "nautilus_receipt.json").read_text(encoding="utf-8"))
    if include_turnover and receipt.get("turnover"):
        expected = expected | {"turnover.csv"}
    paths = {}
    for artifact in receipt["artifacts"]:
        name = artifact["name"]
        logical_name = name.removesuffix(".gz")
        if logical_name not in expected or logical_name in paths:
            raise AssertionError(f"unexpected report artifact {name!r}")
        path = directory / name
        if path.stat().st_size != artifact["size_bytes"] or _sha256_file(path) != artifact["sha256"]:
            raise AssertionError(f"report artifact failed receipt verification: {name}")
        paths[logical_name] = path
    if paths.keys() != expected:
        raise AssertionError(f"missing report artifacts: {expected - paths.keys()}")
    return paths


def _verify_full_report(directory: Path) -> tuple[dict[str, Path], dict[str, int]]:
    expected = {
        "tearsheet.html", "orders.csv", "fills.csv",
        "positions.csv", "account.csv", "portfolio_equity.json",
    }
    paths = _verify_report_artifacts(directory, expected, include_turnover=True)
    row_counts = {}
    for name in ("positions.csv", "account.csv", "turnover.csv"):
        if name not in paths:
            continue
        with _open_csv(paths[name]) as stream:
            row_counts[name] = sum(1 for _ in csv.DictReader(stream))
    if "turnover.csv" in paths:
        with _open_csv(paths["turnover.csv"]) as stream:
            reported_fills = sum(int(row["fills"]) for row in csv.DictReader(stream))
        with _open_csv(paths["fills.csv"]) as stream:
            actual_fills = sum(1 for _ in csv.DictReader(stream))
        if reported_fills != actual_fills:
            raise AssertionError("daily turnover fill counts differ from the native fill ledger")
    return paths, row_counts


def _dir_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def _peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value * (1024 if sys.platform.startswith("linux") else 1))


def _latency_summary(samples: list[float]) -> dict[str, float | int]:
    ordered = sorted(float(value) for value in samples)
    if not ordered:
        return {"samples": 0, "p50_seconds": 0.0, "p95_seconds": 0.0, "max_seconds": 0.0}
    p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]
    return {
        "samples": len(ordered),
        "p50_seconds": round(statistics.median(ordered), 3),
        "p95_seconds": round(p95, 3),
        "max_seconds": round(ordered[-1], 3),
    }


def _runtime_info() -> dict[str, object]:
    import nautilus_trader._libnautilus as native

    def package_version(name: str) -> str | None:
        try:
            return version(name)
        except PackageNotFoundError:
            return None

    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "nautilus_trader": package_version("nautilus-trader"),
        "py_alpha_lib": package_version("py-alpha-lib"),
        "native_extension_sha256": _sha256_file(Path(native.__file__)),
        "repository_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
        ).strip(),
        "repository_dirty": bool(subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, text=True,
        ).strip()),
    }


def _write_receipt(path: Path, output: dict) -> None:
    """Publish a complete receipt after replay, parity checks and cleanup."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(output, handle, sort_keys=True, indent=2, allow_nan=False)
            handle.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _stage_catalogs(root: Path, start_utc: str, end_utc: str):
    started = time.perf_counter()
    catalogs = source_catalog.stage_catalogs(_request(root, start_utc=start_utc, end_utc=end_utc))
    if not isinstance(catalogs, CatalogSet):
        raise TypeError("T/TL staging must return a typed catalog set")
    refs = (catalogs.refs, catalogs.signal_refs, catalogs.execution_routes)
    return refs, time.perf_counter() - started, _peak_rss_bytes()


def _isolated_shared_cache(root: Path):
    return patch.dict(os.environ, {
        "TR_DATA_IO_SOCKET_PATH": "",
        "TR_SHARED_DATA_CACHE_ROOT": str(root / "arrow-cache"),
        "TR_SHARED_DATA_CACHE_BYTES": str(96 * 1024**2),
        "TR_SHARED_DATA_ENTRY_BYTES": str(2 * 1024**2),
    })


@contextmanager
def _local_data_io(root: Path):
    from server.data_io.client import DataIOClient

    socket_path = root / "data.sock"
    receipt_path = root / "data-io-rss.json"
    metrics = {}
    with patch.dict(os.environ, {
        "TR_DATA_IO_SOCKET_PATH": str(socket_path),
        "TR_DATA_IO_ALLOWED_ROOTS": str(root / "catalogs"),
        "TR_DATA_QUERY_CONCURRENCY": "2",
    }):
        (root / "catalogs").mkdir(exist_ok=True)
        process = subprocess.Popen([
            sys.executable, "-m", "tests.benchmarks.native_data_io_process", str(receipt_path),
        ])
        try:
            client = DataIOClient(socket_path, timeout=0.1)
            deadline = time.monotonic() + 5
            while process.poll() is None and time.monotonic() < deadline:
                try:
                    if client.ping():
                        break
                except OSError:
                    pass
                time.sleep(0.05)
            else:
                raise RuntimeError("local Data I/O service did not start")
            yield metrics
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
        if process.returncode != 0 or not receipt_path.is_file():
            raise RuntimeError("local Data I/O service did not record peak RSS")
        metrics.update(json.loads(receipt_path.read_text(encoding="utf-8")))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit-cases", type=int, default=61)
    parser.add_argument("--case-offset", type=int, default=0)
    parser.add_argument(
        "--factor-mode",
        choices=("incremental", "precomputed"),
        help="run one mode to measure its per-process resource high-water; default runs both and checks parity",
    )
    parser.add_argument("--start-utc", default=START_UTC)
    parser.add_argument("--end-utc", default=END_UTC)
    parser.add_argument("--receipt", type=Path,
                        help="atomically save the verified summary outside the temporary replay directory")
    parser.add_argument("--query-memory-mib", type=int, default=256)
    parser.add_argument(
        "--full-report", action="store_true",
        help="verify the full Job report receipt and ledgers; run without this flag for the chronological threshold oracle",
    )
    parser.add_argument("--batch-minutes", type=int, default=2048,
                        help="native replay batch sizing multiplier")
    parser.add_argument(
        "--isolate-staging", action="store_true",
        help="stage in a separate process that exits before trading",
    )
    parser.add_argument(
        "--input-transport", choices=("catalog", "shared", "data-io"), default="catalog",
        help="compare the native Catalog, direct Arrow, or Arrow over a private Data I/O process",
    )
    args = parser.parse_args()
    if not 1 <= args.query_memory_mib <= 256:
        parser.error("--query-memory-mib must be in 1..256")
    if not 1 <= args.batch_minutes <= 2048:
        parser.error("--batch-minutes must be in 1..2048")
    if not 1 <= args.limit_cases <= 61:
        parser.error("--limit-cases must be in 1..61")
    if not 0 <= args.case_offset < 61:
        parser.error("--case-offset must be in 0..60")
    try:
        start_ns = _ns(args.start_utc)
        end_ns = _ns(args.end_utc)
    except (TypeError, ValueError, OverflowError) as exc:
        parser.error(f"invalid UTC replay window: {exc}")
    if start_ns >= end_ns:
        parser.error("--start-utc must precede --end-utc")
    output: dict[str, object] = {}
    with ExitStack() as scope:
        root = Path(scope.enter_context(tempfile.TemporaryDirectory(
            prefix="nautilus-443-tt-policy-", dir="/tmp",
        )))
        if args.input_transport != "catalog":
            scope.enter_context(_isolated_shared_cache(root))
        data_io_metrics = None
        if args.input_transport == "data-io":
            data_io_metrics = scope.enter_context(_local_data_io(root))
        stage_args = (root / "catalogs", args.start_utc, args.end_utc)
        if args.isolate_staging:
            with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
                refs, stage_seconds, stage_process_peak_rss_bytes = pool.submit(
                    _stage_catalogs, *stage_args,
                ).result()
        else:
            refs, stage_seconds, stage_process_peak_rss_bytes = _stage_catalogs(*stage_args)
        catalogs = CatalogSet(*refs)
        inputs, execution_inputs, routes, typed = catalog_set_inputs(catalogs)
        products = tuple(sorted(inputs))
        if len(products) != 2 or len(typed.signal_refs) != 2:
            raise AssertionError(f"expected T and TL signals, got {products!r}")
        instrument_products = _instrument_products(typed, routes)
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
        strategy_cases.append(_threshold_strategy(products))
        strategy_cases = strategy_cases[
            args.case_offset:args.case_offset + args.limit_cases
        ]
        if not strategy_cases:
            parser.error("case offset is past the available policy matrix")
        calendar = build_run_spec_session_calendar(catalogs=catalogs)
        staged_bytes = _dir_bytes(root / "catalogs")
        source_coverage = []
        for refs, filename in (
            (typed.refs, "factor_tester_catalog_receipt.json"),
            (typed.signal_refs, "factor_tester_signal_catalog_receipt.json"),
        ):
            for ref in refs:
                receipt = json.loads((Path(ref.catalog_dir) / filename).read_text(encoding="utf-8"))
                source_coverage.append({
                    key: receipt[key] for key in (
                        "contract_uid", "signal_product_ref", "series_ref", "instrument_id",
                        "source_sha256", "selected_bars_sha256", "selected_clock_sha256",
                        "selected_count", "first_available_ns", "last_available_ns", "trading_end_ns",
                    ) if key in receipt
                })
        staging_peak_rss_bytes = _peak_rss_bytes()
        if staged_bytes > MAX_ARTIFACT_BYTES:
            raise RuntimeError(f"staged replay catalogs exceed {MAX_ARTIFACT_BYTES} bytes")
        modes_to_run = (
            (args.factor_mode,)
            if args.factor_mode is not None
            else ("incremental", "precomputed")
        )
        modes = {mode: {
            "runs": 0, "bars": 0, "orders": 0, "fills": 0,
            "factor_precompute_passes": 0, "precomputed_factor_rows_max": 0,
            "precomputed_factor_bytes_max": 0, "elapsed_seconds": 0.0,
        } for mode in modes_to_run}
        case_summaries = []
        total_replay_seconds = 0.0
        peak_artifact_bytes = staged_bytes
        for index, strategy in enumerate(strategy_cases):
            per_mode = {}
            threshold_oracle = None
            for mode in modes_to_run:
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
                    execution_plan=_execution_plan(
                        (strategy["strategy_id"],), mode,
                        start_utc=args.start_utc, end_utc=args.end_utc,
                    ),
                    session_calendar=calendar,
                    batch_minutes=args.batch_minutes,
                    inspect_outputs=True,
                    execution_inputs=execution_inputs,
                    execution_routes=routes,
                    factor_mode=mode,
                    trace_path=trace_path,
                    query_memory_limit_bytes=args.query_memory_mib * 1024 * 1024,
                    input_transport="catalog" if args.input_transport == "catalog" else "shared",
                    report_outputs=frozenset({
                        "backtest_report", "backtest_orders", "backtest_fills",
                        "backtest_positions", "backtest_account", "backtest_turnover",
                        "backtest_portfolio_equity",
                    }) if args.full_report else frozenset({"backtest_orders", "backtest_fills"}),
                    bypass_engine_logging=True,
                )
                elapsed = time.perf_counter() - replay_started
                report_peak_rss_bytes = _peak_rss_bytes()
                total_replay_seconds += elapsed
                if args.full_report:
                    from tests.benchmarks.native_report_verification import summarize_portfolio_equity

                    report_paths, report_rows = _verify_full_report(report_dir)
                    equity_path = report_paths["portfolio_equity.json"]
                    with equity_path.open("rb") as stream:
                        equity = summarize_portfolio_equity(stream)
                else:
                    report_rows = None
                    report_paths = _verify_report_artifacts(report_dir, {"orders.csv", "fills.csv"})
                orders, fills = _summarize_ledgers(
                    report_paths["orders.csv"], report_paths["fills.csv"],
                )
                order_count = int(orders["rows"])
                fill_count = int(fills["rows"])
                if order_count != result["orders"]:
                    raise AssertionError("exported order count differs from the engine cache")
                family = strategy["family"]
                is_group = isinstance(family, CrossSectionalGroup)
                allows_empty_group = is_group and family.screen_rule != "disabled"
                if not allows_empty_group and (not order_count or not fill_count):
                    raise AssertionError(
                        f"{strategy['strategy_id']} {mode} produced no actual orders or fills"
                    )
                if bool(order_count) != bool(fill_count):
                    raise AssertionError(
                        f"{strategy['strategy_id']} {mode} orders and fills disagree on an empty result"
                    )
                fill_ids = set(fills["execution_instrument_ids"])
                if is_group:
                    expected_group = family.group_index
                    has_expected_group_fill = (
                        family.screen_rule != "disabled"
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
                threshold_oracle_matches = None if args.full_report else False
                if isinstance(family, ThresholdState) and not args.full_report:
                    if threshold_oracle is None:
                        slots = result["strategy_output_slots"][strategy["strategy_id"]]
                        threshold_oracle = threshold_target_oracle(
                            trace_path,
                            slots=slots,
                            products=products,
                            q_entry=family.quantile_entry,
                            q_exit=family.quantile_exit,
                        )
                    expected_timestamps, expected_targets = threshold_oracle
                    assert_threshold_orders_follow_oracle(
                        report_dir,
                        timestamps=expected_timestamps,
                        targets=expected_targets,
                        products=products,
                        instrument_products=instrument_products,
                    )
                    threshold_oracle_matches = True
                if orders["denied_orders"]:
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
                    "batch_count": result["batch_count"],
                    "max_batch_bars": result["max_batch_bars"],
                    "orders": order_count,
                    "fills": fill_count,
                    "route_count": result["execution_route_count"],
                    "strategy_publications": strategy_publications[0],
                    "factor_plan_nodes": result["factor_plan_nodes"],
                    "factor_precompute_passes": result["factor_precompute_passes"],
                    "precomputed_factor_rows": result["precomputed_factor_rows"],
                    "precomputed_factor_bytes": result["precomputed_factor_bytes"],
                    "factor_trace_sha256": _sha256_file(trace_path),
                    "orders_semantics": orders["semantic_sha256"],
                    "fills_semantics": fills["semantic_sha256"],
                    "execution_instrument_ids": fills["execution_instrument_ids"],
                    "threshold_order_oracle_matches": threshold_oracle_matches,
                    "elapsed_seconds": round(elapsed, 3),
                    "report_bytes": _dir_bytes(report_dir),
                    **({
                        "full_report_rows": report_rows,
                        "portfolio_equity": equity,
                        "turnover": result["reports"].get("turnover"),
                    } if args.full_report else {}),
                    "process_peak_rss_after_precompute_bytes": (
                        (result["factor_precompute_replay"] or {}).get(
                            "process_peak_rss_bytes"
                        )
                    ),
                    "process_peak_rss_after_trading_bytes": result["process_peak_rss_bytes"],
                    "process_peak_rss_after_reports_bytes": report_peak_rss_bytes,
                    "process_peak_rss_after_ledger_checks_bytes": _peak_rss_bytes(),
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
                aggregate["orders"] += order_count
                aggregate["fills"] += fill_count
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
            has_mode_parity = set(per_mode) == {"incremental", "precomputed"}
            if has_mode_parity:
                parity_fields = ["factor_trace_sha256", "orders_semantics", "fills_semantics"]
                if args.full_report:
                    parity_fields.append("portfolio_equity")
                for field in parity_fields:
                    if per_mode["incremental"][field] != per_mode["precomputed"][field]:
                        raise AssertionError(
                            f"{strategy['strategy_id']} {field} differ across execution modes"
                        )
            family = strategy["family"]
            case_summary = {
                "strategy_id": strategy["strategy_id"],
                "family_kind": "cross_sectional_group" if isinstance(
                    family, CrossSectionalGroup,
                ) else "threshold",
                "factor_trace_order_fill_parity": True if has_mode_parity else None,
                "portfolio_equity_parity": True if has_mode_parity and args.full_report else None,
                "execution_modes": per_mode,
            }
            if isinstance(family, CrossSectionalGroup):
                case_summary.update({
                    "position_policy": family.position_policy,
                    "rebalance_trigger": family.rebalance_trigger,
                    "allocation_policy": family.allocation_policy,
                    "screen_rule": family.screen_rule,
                    "screen_lower": family.screen_lower,
                    "screen_upper": family.screen_upper,
                    "group_index": family.group_index,
                    "sizing_transform": family.sizing_transform,
                    "volatility_warmup": family.volatility_warmup,
                })
            else:
                case_summary.update({
                    "side_mode": family.side_mode,
                    "threshold_mode": family.threshold_mode,
                    "quantile_entry": family.quantile_entry,
                    "quantile_exit": family.quantile_exit,
                    "screen_rule": "disabled",
                })
            case_summaries.append(case_summary)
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
            args.case_offset == 0 and args.limit_cases == 61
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
            "acceptance_scope": "requested LocalCNFutures T/TL causal MIN1 window; real listed contracts; diagnostic account/fees/factor; native Rust strategy and Nautilus matching",
            "window_utc": [args.start_utc, args.end_utc],
            "runtime": _runtime_info(),
            "source_coverage": source_coverage,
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
            "screening_policy_cases_with_orders": sum(
                count > 0 for count in screened_orders.values()
            ),
            "case_offset": args.case_offset,
            "cases_executed": len(strategy_cases),
            "factor_mode_selection": args.factor_mode or "both",
            "factor_modes": {
                mode: {
                    **summary,
                    "elapsed_seconds": round(summary["elapsed_seconds"], 3),
                }
                for mode, summary in modes.items()
            },
            "factor_trace_order_fill_parity": (
                all(case["factor_trace_order_fill_parity"] for case in case_summaries)
                if args.factor_mode is None else None
            ),
            "execution_ids_are_physical": execution_ids <= physical_ids
                and execution_ids.isdisjoint(signal_ids),
            "staging_seconds": round(stage_seconds, 3),
            "isolated_staging": args.isolate_staging,
            "input_transport": args.input_transport,
            "report_format": "full" if args.full_report else "execution",
            "staging_process_peak_rss_bytes": stage_process_peak_rss_bytes,
            "replay_seconds_total": round(total_replay_seconds, 3),
            "replay_case_latency_seconds": {
                mode: _latency_summary([
                    case["execution_modes"][mode]["elapsed_seconds"]
                    for case in case_summaries
                ])
                for mode in modes_to_run
            },
            "staged_catalog_bytes": staged_bytes,
            "query_memory_mib": args.query_memory_mib,
            "batch_minutes": args.batch_minutes,
            "process_peak_rss_after_staging_bytes": staging_peak_rss_bytes,
            "temporary_artifact_bytes_peak": peak_artifact_bytes,
            "process_peak_rss_bytes": _peak_rss_bytes(),
            "temporary_artifacts_removed": True,
            "cache_state": "OS page cache uncontrolled",
        }
    output["data_io_process_peak_rss_bytes"] = (
        data_io_metrics["peak_rss_bytes"] if data_io_metrics is not None else None
    )
    if args.receipt is not None:
        _write_receipt(args.receipt, output)
    print(json.dumps(output, sort_keys=True))

if __name__ == "__main__":
    main()
