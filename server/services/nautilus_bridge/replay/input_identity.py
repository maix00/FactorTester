"""Attest the market data consumed by a native strategy replay."""

from server.jobs.assurance import canonical_hash


def _catalog_digest(receipt):
    # Worker locations, filesystem timestamps and staging metrics vary when
    # the same source is staged for another attempt.
    volatile = {
        "source_path", "source_mtime_ns", "elapsed_ms", "process_peak_rss_bytes",
        "max_batch_bars",
    }
    identity = {key: value for key, value in receipt.items() if key not in volatile}
    identity["catalog_files"] = sorted(receipt["catalog_files"], key=lambda item: item["path"])
    return canonical_hash(identity)


def market_input_digest(
    signals, physical, routes, route_provenance, additional_catalogs, *,
    bar_types, subscription_params, field_streams,
):
    """Hash verified receipts and the exact roll inputs passed to Nautilus."""
    signal_hashes = {product: _catalog_digest(row[2]) for product, row in signals.items()}
    physical_hashes = signal_hashes if physical is signals else {
        key: _catalog_digest(row[2]) for key, row in physical.items()
    }
    return canonical_hash({
        "schema_version": 1,
        "signals": [(str(product), digest) for product, digest in signal_hashes.items()],
        "physical": sorted(physical_hashes.values()),
        "execution_routes": [
            (provenance, physical_hashes.get(route.get("execution_catalog_key")))
            for route, provenance in zip(routes, route_provenance, strict=True)
        ],
        "additional_catalogs": [
            {
                **{field: value for field, value in item.items() if field not in {"root", "receipt"}},
                "catalog_sha256": _catalog_digest(item["receipt"]),
            }
            for item in additional_catalogs
        ],
        "bar_types": bar_types,
        "subscriptions": subscription_params,
        "field_streams": field_streams,
    })
