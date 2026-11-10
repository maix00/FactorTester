"""Bounded memory budgets for native strategy replay."""

from __future__ import annotations

MAX_PRECOMPUTED_FACTOR_BYTES = 256 * 1024 * 1024
MIN_CATALOG_QUERY_MEMORY_BYTES = 128 * 1024 * 1024
MAX_CATALOG_QUERY_MEMORY_BYTES = 256 * 1024 * 1024
CATALOG_QUERY_MEMORY_BYTES_PER_SOURCE = 12 * 1024 * 1024


def catalog_query_memory_budget(source_count: int) -> int:
    """Bound Nautilus/DataFusion query memory by opened source count."""
    if isinstance(source_count, bool) or not isinstance(source_count, int) or source_count < 1:
        raise ValueError("catalog query memory budget requires at least one source")
    return min(
        MAX_CATALOG_QUERY_MEMORY_BYTES,
        max(
            MIN_CATALOG_QUERY_MEMORY_BYTES,
            source_count * CATALOG_QUERY_MEMORY_BYTES_PER_SOURCE,
        ),
    )
