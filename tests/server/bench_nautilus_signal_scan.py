"""Read-only LocalCNFutures continuous-signal scan benchmark.

This consumes each selected source through the production Arrow scanner but
does not stage catalogs, retain Bars, build Nautilus, or run a backtest.

Example::

    conda run -n GTHT python -m tests.server.bench_nautilus_signal_scan \
        --samples 3 --cache-state warm
"""
from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
import resource
import statistics
import sys
from time import perf_counter

import pyarrow.parquet as pq

from sources.LocalCNFutures.nautilus_catalog import (
    _backward_adjustments, _iter_signal_bars, _signal_selection,
)


def _peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value * (1024 if sys.platform.startswith("linux") else 1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--cache-state", choices=("cold", "warm", "unknown"), default="unknown")
    args = parser.parse_args()
    if not 1 <= args.samples <= 10:
        parser.error("--samples must be in 1..10")

    variants = (
        ("T.CFE", "primary_causal_back_adjusted"),
        ("T.CFE", "secondary_causal_back_adjusted"),
        ("TL.CFE", "primary_causal_back_adjusted"),
        ("TL.CFE", "secondary_causal_back_adjusted"),
    )
    selections = tuple(
        _signal_selection(
            f"Product/Futures/CNFutures/_products/{product}/_series/{variant}"
        )
        for product, variant in variants
    )
    factors = _backward_adjustments({
        item["backing_product_name"] for item in selections
    })
    results = []
    for (product, variant), selection in zip(variants, selections, strict=True):
        source = Path(selection["source_path"])
        metadata = pq.ParquetFile(source).metadata
        samples = []
        count = 0
        for _ in range(args.samples):
            started = perf_counter()
            count = sum(1 for _bar in _iter_signal_bars(
                selection, start_ns=0, end_ns=9_223_372_036_854_775_807,
                backward_factors=factors,
            ))
            samples.append(round((perf_counter() - started) * 1000, 2))
        if count != metadata.num_rows:
            raise RuntimeError(
                f"{product}/{variant}: selected {count} of {metadata.num_rows} rows"
            )
        results.append({
            "product": product,
            "variant": variant,
            "rows": count,
            "source_bytes": source.stat().st_size,
            "median_ms": round(statistics.median(samples), 2),
            "max_ms": max(samples),
            "samples_ms": samples,
        })
    print(json.dumps({
        "benchmark": "local_cnfutures_signal_scan_v1",
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cache_state": args.cache_state,
        "sample_count_per_series": args.samples,
        "retains_bars": False,
        "batch_size": 2048,
        "process_peak_rss_bytes": _peak_rss_bytes(),
        "series": results,
    }, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
