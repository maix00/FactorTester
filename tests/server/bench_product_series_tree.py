"""Bounded benchmark for real continuous-series product tree projection.

This exercises the cached local Manager catalog and bounded SQLite leaf index.
It does not start Flask, a browser, a data server, or read Parquet Bars.

Example::

    conda run -n GTHT python -m tests.server.bench_product_series_tree --samples 21
"""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
import time
import tracemalloc

from server.manager.services.client_product_catalog import ClientProductCatalogMixin
from server.modules.shared.price_services import cached_products
from server.services.product_catalog_projection import (
    product_source_descriptors,
    source_ids_by_product_path,
)
from server.services.product_tree_pages import product_tree_pages
from tools.products.classifier_paths import (
    CONTINUOUS_SERIES_CLASS_PATH,
    classifier_object_path,
)


def _p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[max(0, (95 * len(ordered) + 99) // 100 - 1)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=21)
    parser.add_argument("--page-size", type=int, default=50)
    parser.add_argument("--query", default="secondary")
    args = parser.parse_args()
    if not 3 <= args.samples <= 31:
        parser.error("--samples must be in 3..31")
    if not 1 <= args.page_size <= 100:
        parser.error("--page-size must be in 1..100")

    products = tuple(cached_products())
    series = tuple(
        item
        for product in products
        for item in product.get_series_variants()
        if getattr(item, "selectable_product", False)
    )
    if not series:
        raise RuntimeError("no selectable LocalCNFutures continuous series")
    sample_path = classifier_object_path(series[0])

    started = time.perf_counter()
    descriptors = product_source_descriptors()
    descriptor_seconds = time.perf_counter() - started
    source_ids = source_ids_by_product_path(
        (sample_path,), descriptors,
    ).get(sample_path, ())
    if not source_ids:
        raise RuntimeError(f"series path has no declared source family: {sample_path}")

    def page(*, query: str = "") -> dict:
        return ClientProductCatalogMixin.contract_tree_page(
            path=CONTINUOUS_SERIES_CLASS_PATH,
            source_ids=source_ids,
            catalog=True,
            query=query,
            page=1,
            limit=args.page_size,
        )

    # Capture cold-index Python allocations separately from latency: tracing
    # materially slows the JSON/SQLite projection on this small workload.
    tracemalloc.start()
    memory_page = page()
    current_bytes, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    if memory_page["total"] != len(series):
        raise RuntimeError("memory sample returned an incomplete series catalog")
    product_tree_pages.clear()

    started = time.perf_counter()
    cold_page = page()
    cold_page_seconds = time.perf_counter() - started

    page_samples = []
    for _ in range(args.samples):
        started = time.perf_counter()
        warm_page = page()
        page_samples.append(time.perf_counter() - started)

    started = time.perf_counter()
    cold_search = page(query=args.query)
    cold_search_seconds = time.perf_counter() - started
    search_samples = []
    for _ in range(args.samples):
        started = time.perf_counter()
        page(query=args.query)
        search_samples.append(time.perf_counter() - started)

    print(json.dumps({
        "benchmark": "local_product_series_tree_v1",
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cache_state": "cold tree/index followed by warm process-local SQLite index",
        "products": len(products),
        "selectable_series_refs": len(series),
        "source_families": list(source_ids),
        "series_tree_total": cold_page["total"],
        "page_size": args.page_size,
        "source_descriptor_cold_ms": round(descriptor_seconds * 1000, 3),
        "cold_page_ms": round(cold_page_seconds * 1000, 3),
        "cold_page_tracemalloc_current_bytes": current_bytes,
        "cold_page_tracemalloc_peak_bytes": peak_bytes,
        "warm_page_ms_median": round(statistics.median(page_samples) * 1000, 3),
        "warm_page_ms_p95": round(_p95(page_samples) * 1000, 3),
        "warm_page_ms_max": round(max(page_samples) * 1000, 3),
        "page_samples": len(page_samples),
        "search": args.query,
        "search_total": cold_search["total"],
        "cold_search_ms": round(cold_search_seconds * 1000, 3),
        "warm_search_ms_median": round(statistics.median(search_samples) * 1000, 3),
        "warm_search_ms_p95": round(_p95(search_samples) * 1000, 3),
        "warm_search_ms_max": round(max(search_samples) * 1000, 3),
        "search_samples": len(search_samples),
        "bars_read": 0,
        "scope": "Python catalog projection and local SQLite leaf index only; excludes HTTP, browser, remote nodes and backtest execution",
    }, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
