"""Compare repeated and shared scans when two series use the same Parquet.

The default reads the real local T.CFE continuous MIN1 source. It streams
primary raw and causal back-adjusted projections without retaining Bars or
writing catalogs. OS page-cache state is not controlled by this benchmark.

Example::

    conda run -n GTHT python -m tests.server.bench_product_series_reuse --samples 3
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, time as datetime_time, timedelta
import hashlib
import json
import platform
import resource
import statistics
import sys
import time
from zoneinfo import ZoneInfo
import tracemalloc

import pyarrow.parquet as pq

from server.services.nautilus_bridge.catalog import _bar_digest_line
from sources.LocalCNFutures.nautilus_catalog import (
    _backward_adjustments, _iter_signal_bar_groups, _iter_signal_bars,
    _signal_selection,
)


def _percentile95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, (95 * len(ordered) + 99) // 100 - 1)]


def _scan_separately(selections, *, start_ns, end_ns, factors):
    counts, digests = [], []
    for selection in selections:
        digest = hashlib.sha256()
        count = 0
        for bar in _iter_signal_bars(
            selection, start_ns=start_ns, end_ns=end_ns,
            backward_factors=factors,
        ):
            digest.update(_bar_digest_line(bar))
            count += 1
        counts.append(count)
        digests.append(digest.hexdigest())
    return counts, digests


def _scan_grouped(selections, *, start_ns, end_ns, factors):
    counts = [0] * len(selections)
    digests = [hashlib.sha256() for _ in selections]
    for row in _iter_signal_bar_groups(
        tuple(selections), start_ns=start_ns, end_ns=end_ns,
        backward_factors=factors,
    ):
        for index, bar in enumerate(row):
            digests[index].update(_bar_digest_line(bar))
            counts[index] += 1
    return counts, [item.hexdigest() for item in digests]


def _measure(scanner, selections, *, start_ns, end_ns, factors, samples):
    durations = []
    expected = None
    for _ in range(samples + 1):
        started = time.perf_counter()
        result = scanner(
            selections, start_ns=start_ns, end_ns=end_ns, factors=factors,
        )
        elapsed = time.perf_counter() - started
        if expected is not None and result != expected:
            raise RuntimeError("series output changed between benchmark scans")
        expected = result
        durations.append(elapsed)

    # Measure Python-tracked peak memory in a separate pass so instrumentation
    # does not contaminate the reported scan timings.
    tracemalloc.start()
    result = scanner(
        selections, start_ns=start_ns, end_ns=end_ns, factors=factors,
    )
    current_bytes, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    if result != expected:
        raise RuntimeError("memory sample differs from timed samples")
    return {
        "warmup_discarded": 1,
        "samples": samples,
        "median_ms": round(statistics.median(durations[1:]) * 1000, 2),
        "p95_ms": round(_percentile95(durations[1:]) * 1000, 2),
        "max_ms": round(max(durations[1:]) * 1000, 2),
        "counts": result[0],
        "checksums": result[1],
        "tracemalloc_current_bytes": current_bytes,
        "tracemalloc_peak_bytes": peak_bytes,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", default="T.CFE")
    parser.add_argument("--start-date", default="2025-05-19")
    parser.add_argument("--end-date", default="2025-05-22")
    parser.add_argument("--samples", type=int, default=3)
    args = parser.parse_args()
    if not 1 <= args.samples <= 10:
        parser.error("--samples must be in 1..10")

    product_name = str(args.product).strip()
    if not product_name or "/" in product_name or "::" in product_name:
        parser.error("--product must be one source product name such as T.CFE")
    prefix = "Product/Futures/ContinuousSeries/_products/"
    selections = tuple(
        _signal_selection(f"{prefix}{product_name}::{variant}")
        for variant in ("primary_raw", "primary_causal_back_adjusted")
    )
    source = selections[0]["source_path"]
    if any(item["source_path"] != source for item in selections):
        raise RuntimeError("benchmark variants do not share one backing file")
    parquet = pq.ParquetFile(source)
    factors = _backward_adjustments({item["backing_product_name"] for item in selections})
    start_day = date.fromisoformat(args.start_date)
    end_day = date.fromisoformat(args.end_date)
    if start_day > end_day:
        parser.error("--start-date must be on or before --end-date")
    timezone = ZoneInfo("Asia/Shanghai")
    start_at = datetime.combine(start_day, datetime_time.min, tzinfo=timezone)
    end_at = datetime.combine(end_day + timedelta(days=1), datetime_time.min, tzinfo=timezone)
    start_ns = int(start_at.timestamp()) * 1_000_000_000
    end_ns = int(end_at.timestamp()) * 1_000_000_000 - 1
    scan_calls = {"separate": 0, "grouped": 0}
    original = pq.ParquetFile

    def count_open(mode):
        def wrapper(path, *args, **kwargs):
            scan_calls[mode] += 1
            return original(path, *args, **kwargs)
        return wrapper

    pq.ParquetFile = count_open("separate")
    separate = _measure(
        _scan_separately, selections, start_ns=start_ns, end_ns=end_ns,
        factors=factors, samples=args.samples,
    )
    separate_scans = scan_calls["separate"]
    pq.ParquetFile = count_open("grouped")
    grouped = _measure(
        _scan_grouped, selections, start_ns=start_ns, end_ns=end_ns,
        factors=factors, samples=args.samples,
    )
    grouped_scans = scan_calls["grouped"]
    pq.ParquetFile = original
    if separate["counts"] != grouped["counts"] or separate["checksums"] != grouped["checksums"]:
        raise RuntimeError("shared and repeated scans produced different series output")

    result = {
        "benchmark": "same_file_continuous_series_scan_v1",
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "product": product_name,
        "source_path": source,
        "source_bytes": __import__("pathlib").Path(source).stat().st_size,
        "source_rows": parquet.metadata.num_rows,
        "source_row_groups": parquet.metadata.num_row_groups,
        "max_row_group_rows": max(
            parquet.metadata.row_group(index).num_rows
            for index in range(parquet.metadata.num_row_groups)
        ),
        "series": [item["series_ref"] for item in selections],
        "trading_window": [args.start_date, args.end_date],
        "os_page_cache": "uncontrolled; one process warmup discarded per mode",
        "retains_full_bars": False,
        "peak_rss_process_bytes_after_both_modes": int(
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            * (1024 if sys.platform.startswith("linux") else 1)
        ),
        "separate": {**separate, "parquet_opens_per_sample_run": 2,
                     "observed_parquet_opens_including_warmup_and_memory_pass": separate_scans},
        "shared": {**grouped, "parquet_opens_per_sample_run": 1,
                   "observed_parquet_opens_including_warmup_and_memory_pass": grouped_scans},
        "scope": "real source Arrow row-group scan and price projection; excludes catalog writes, HTTP, browser, Manager, and backtest execution",
    }
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
