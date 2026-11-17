"""Attest the market data consumed by a native strategy replay."""

from server.jobs.assurance import canonical_hash


def _catalog_digest(receipt, *, inventory_rolls=False):
    # Worker locations, filesystem timestamps and staging metrics vary when
    # the same source is staged for another attempt.
    volatile = {
        "source_path", "source_mtime_ns", "elapsed_ms", "process_peak_rss_bytes",
        "max_batch_bars",
    }
    if not inventory_rolls:
        # Existing retries retain their market identity when these clocks are unused.
        volatile.add("trading_day_closes")
    identity = {key: value for key, value in receipt.items() if key not in volatile}
    identity["catalog_files"] = sorted(receipt["catalog_files"], key=lambda item: item["path"])
    if "route_observations" in identity:
        # The resolved routes already hash availability_basis. Keep an older
        # receipt and its explicit first-Bar equivalent identical on retry.
        identity["route_observations"] = [
            {key: value for key, value in row.items() if key != "availability_basis"}
            for row in receipt["route_observations"]
        ]
    return canonical_hash(identity)


def market_input_digest(
    signals, physical, routes, route_provenance, additional_catalogs, *,
    bar_types, subscription_params, field_streams, inventory_rolls=False, margins=None,
):
    """Hash verified receipts and the exact roll inputs passed to Nautilus."""
    signal_hashes = {
        product: _catalog_digest(row[2], inventory_rolls=inventory_rolls)
        for product, row in signals.items()
    }
    physical_hashes = signal_hashes if physical is signals else {
        key: _catalog_digest(row[2], inventory_rolls=inventory_rolls)
        for key, row in physical.items()
    }
    return canonical_hash({
        "schema_version": 1,
        **({"historical_margin_schedules": margins} if margins else {}),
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
