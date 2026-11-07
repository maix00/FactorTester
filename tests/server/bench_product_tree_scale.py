"""Bounded synthetic scale benchmark for the product-tree leaf index.

This measures the first paged projection, first complete search-index build,
and repeated searches. It does not start Flask, a browser, a source provider,
or a backtest. The temporary SQLite index is capped at 64 MiB and is deleted
when the benchmark exits.

Example::

    conda run -n GTHT python -m tests.server.bench_product_tree_scale --count 50000
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import platform
import resource
import statistics
import sys
import time

from server.services.product_tree_pages import ProductTreePages


@dataclass(frozen=True, slots=True)
class SyntheticProduct:
    ordinal: int
    name: str


def _p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[max(0, (95 * len(ordered) + 99) // 100 - 1)]


def _peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value * (1024 if sys.platform.startswith("linux") else 1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--page-size", type=int, default=50)
    args = parser.parse_args()
    if not 1_000 <= args.count <= 50_000:
        parser.error("--count must be in 1000..50000 to stay within the disk budget")
    if not 3 <= args.samples <= 21:
        parser.error("--samples must be in 3..21")
    if not 1 <= args.page_size <= 100:
        parser.error("--page-size must be in 1..100")

    items = tuple(
        SyntheticProduct(index, f"synthetic-{index:05d}")
        for index in range(args.count)
    )
    pages = ProductTreePages(
        max_objects=args.count, max_scopes=1, disk_mib=64,
    )
    scope = ("synthetic-product-tree", args.count)

    def object_path(item: SyntheticProduct) -> str:
        return f"Product/Synthetic/_products/{item.name}"

    def project(item: SyntheticProduct, key: str) -> dict:
        return {
            "key": key,
            "title": item.name,
            "product_name": item.name,
            "product_path": key,
            "product_ref": f"product:{key}",
            "source_ids": [],
        }

    def read_page(query: str = "") -> dict:
        return pages.page(
            scope=scope, objects=items, object_path=object_path,
            project=project, query=query, page=1, limit=args.page_size,
        )

    try:
        started = time.perf_counter()
        first_page = read_page()
        cold_page_ms = (time.perf_counter() - started) * 1000
        if first_page["total"] != args.count or len(first_page["nodes"]) != args.page_size:
            raise RuntimeError("paged index returned an incomplete product page")

        query = f"synthetic-{args.count - 1:05d}"
        started = time.perf_counter()
        first_search = read_page(query)
        cold_search_ms = (time.perf_counter() - started) * 1000
        if first_search["total"] != 1 or len(first_search["nodes"]) != 1:
            raise RuntimeError("search index did not return the unique target product")

        warm_search_ms = []
        for _ in range(args.samples):
            started = time.perf_counter()
            result = read_page(query)
            warm_search_ms.append((time.perf_counter() - started) * 1000)
            if result["total"] != 1:
                raise RuntimeError("warm search returned an incomplete result")

        db = pages._connection()
        index_bytes = (
            db.execute("PRAGMA page_count").fetchone()[0]
            * db.execute("PRAGMA page_size").fetchone()[0]
        )
        if index_bytes > 64 * 1024 * 1024:
            raise RuntimeError("synthetic index exceeded its 64 MiB storage cap")
        print(json.dumps({
            "benchmark": "product_tree_synthetic_scale_v1",
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "products": args.count,
            "page_size": args.page_size,
            "query": query,
            "cold_page_ms": round(cold_page_ms, 2),
            "cold_search_index_build_ms": round(cold_search_ms, 2),
            "warm_search_samples": args.samples,
            "warm_search_median_ms": round(statistics.median(warm_search_ms), 2),
            "warm_search_p95_ms": round(_p95(warm_search_ms), 2),
            "warm_search_max_ms": round(max(warm_search_ms), 2),
            "sqlite_index_bytes": index_bytes,
            "sqlite_disk_cap_bytes": 64 * 1024 * 1024,
            "process_peak_rss_bytes": _peak_rss_bytes(),
            "scope": "synthetic ProductTreePages index only; excludes product construction, HTTP, UI and backtest",
        }, sort_keys=True, indent=2))
    finally:
        pages.clear()


if __name__ == "__main__":
    main()
