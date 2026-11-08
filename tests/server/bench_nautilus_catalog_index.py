"""Synthetic, bounded benchmark for typed catalog construction and routing.

This measures identity/index work only. It does not read Parquet, build a
Nautilus engine, process Bars, or model browser/Job latency.

Example::

    conda run -n GTHT python -m tests.server.bench_nautilus_catalog_index
"""
from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
import resource
import statistics
import sys
import time
import tracemalloc

from traderesearch_data.nautilus import (
    CatalogMemberRef,
    CatalogSet,
    ExecutionRouteRef,
    SignalCatalogRef,
)


def _max_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value * (1024 if sys.platform.startswith("linux") else 1))


def _percentile95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[max(0, (95 * len(ordered) + 99) // 100 - 1)]


def _catalog_set(series_count: int, route_count: int) -> CatalogSet:
    signals = tuple(
        SignalCatalogRef(
            authority=f"source-{index % 5}",
            bundle_id=f"bundle-{index % 10}",
            member_id=f"member-{index % 20}",
            series_ref=f"series-{index}",
            product_ref=f"product-{index}",
            source_product_ref=f"source-product-{index}",
            instrument_id=f"SIGNAL-{index}.BACKTEST",
            catalog_dir=Path(f"/benchmark/signals/{index}"),
            bar_type="1-MINUTE-LAST-EXTERNAL",
            price_basis="causal-back-adjusted",
        )
        for index in range(series_count)
    )
    signal_by_route = [index % series_count for index in range(route_count)]
    physical = tuple(
        CatalogMemberRef(
            authority=f"execution-{index % 5}",
            bundle_id=f"execution-bundle-{index % 10}",
            member_id=f"execution-member-{index % 20}",
            product_ref=f"physical-{index}",
            source_product_ref=f"source-product-{signal_by_route[index]}",
            contract_uid=f"CFFEX|F|P{signal_by_route[index]}|{index // series_count:06d}",
            catalog_dir=Path(f"/benchmark/execution/{index}"),
            bar_type="1-MINUTE-LAST-EXTERNAL",
        )
        for index in range(route_count)
    )
    routes = tuple(
        ExecutionRouteRef(
            signal_ref=signals[signal_by_route[index]],
            execution_ref=physical[index],
            effective_at_ns=1_000_000_000 + (index // series_count) * 1_000,
            observed_at_ns=1_000_000_000 + (index // series_count) * 1_000,
            mapping_ref=f"mapping-{index}",
            availability_basis="source_timestamp",
        )
        for index in range(route_count)
    )
    return CatalogSet(physical, signals, routes)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--series", type=int, default=500)
    parser.add_argument("--routes-per-series", type=int, default=20)
    parser.add_argument("--queries", type=int, default=500_000)
    parser.add_argument("--samples", type=int, default=21)
    args = parser.parse_args()
    if not 1 <= args.series <= 2_000:
        parser.error("--series must be in 1..2000")
    if not 1 <= args.routes_per_series <= 1_000:
        parser.error("--routes-per-series must be in 1..1000")
    if not 1 <= args.queries <= 2_000_000:
        parser.error("--queries must be in 1..2000000")
    if not 3 <= args.samples <= 31:
        parser.error("--samples must be in 3..31")

    rss_before = _max_rss_bytes()
    build_seconds: list[float] = []
    current_bytes: list[int] = []
    peak_bytes: list[int] = []
    catalogs = None
    for sample in range(args.samples + 1):
        tracemalloc.start()
        started = time.perf_counter()
        catalogs = _catalog_set(args.series, args.series * args.routes_per_series)
        elapsed = time.perf_counter() - started
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        if sample:
            build_seconds.append(elapsed)
            current_bytes.append(current)
            peak_bytes.append(peak)
        if sample < args.samples:
            del catalogs
    assert catalogs is not None
    rss_peak = _max_rss_bytes()

    signal_refs = catalogs.signal_refs
    latencies: list[float] = []
    checksums: list[int] = []
    for sample in range(args.samples + 1):
        checksum = 0
        started = time.perf_counter()
        for query in range(args.queries):
            signal_index = query % args.series
            route_index = (query // args.series) % args.routes_per_series
            available_at_ns = 1_000_000_000 + route_index * 1_000
            route = catalogs.route_at(
                signal_refs[signal_index].product_ref, available_at_ns,
            )
            checksum += route.effective_at_ns
        elapsed = time.perf_counter() - started
        if sample:
            latencies.append(elapsed)
            checksums.append(checksum)
    if len(set(checksums)) != 1:
        raise RuntimeError("route lookup results changed between samples")

    result = {
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cache": "synthetic objects in process memory",
        "series": args.series,
        "physical_catalog_refs": args.series * args.routes_per_series,
        "execution_routes": args.series * args.routes_per_series,
        "queries_per_sample": args.queries,
        "warmup_samples_discarded": 1,
        "measured_samples": len(latencies),
        "catalog_build_seconds_median": statistics.median(build_seconds),
        "catalog_build_seconds_p95": _percentile95(build_seconds),
        "tracemalloc_current_bytes_median": int(statistics.median(current_bytes)),
        "tracemalloc_peak_bytes_max": max(peak_bytes),
        "process_max_rss_before_build_bytes": rss_before,
        "process_max_rss_after_build_bytes": rss_peak,
        "process_max_rss_increase_bytes": max(0, rss_peak - rss_before),
        "query_seconds_median": statistics.median(latencies),
        "query_seconds_p95": _percentile95(latencies),
        "query_seconds_max": max(latencies),
        "queries_per_second_median": args.queries / statistics.median(latencies),
        "checksum": checksums[0],
        "scope": "CatalogSet construction and route_at only; excludes source I/O, Parquet, Bars, factor evaluation, matching, reports and Job orchestration",
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
