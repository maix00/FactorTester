"""Nautilus custom-data wire type for Alpha term-curve snapshots."""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Any
import hashlib


@lru_cache(maxsize=1)
def _snapshot_type():
    from nautilus_trader.model.custom import customdataclass

    @customdataclass()
    class FactorTermCurveSnapshot:
        schema_version: int = 1
        product_ref: str = ""
        column: str = ""
        days_to_maturity_json: str = "[]"
        values_json: str = "[]"

    return FactorTermCurveSnapshot


def register_term_curve_snapshot_type() -> Any:
    """Register the compact Arrow/JSON payload used by both replay passes."""
    from nautilus_trader.model import register_custom_data_class

    data_class = _snapshot_type()
    register_custom_data_class(data_class)
    return data_class


def make_term_curve_snapshot(
    *, product_ref: str, column: str, days_to_maturity: list[float],
    values: list[float | None], ts_event: int, ts_init: int,
):
    from nautilus_trader.model import CustomData, DataType

    data_class = register_term_curve_snapshot_type()
    payload = data_class(
        schema_version=1,
        product_ref=product_ref,
        column=column,
        days_to_maturity_json=json.dumps(days_to_maturity, separators=(",", ":")),
        values_json=json.dumps(values, separators=(",", ":")),
        ts_event=ts_event,
        ts_init=ts_init,
    )
    return CustomData(
        DataType("FactorTermCurveSnapshot", None, None),
        payload,
    )


def write_term_curve_catalog(events, root: str | Path) -> dict[str, Any]:
    """Write a bounded custom-data stream for Nautilus' catalog replay merge."""
    from nautilus_trader.persistence import ParquetDataCatalog

    ordered_events = isinstance(events, (tuple, list))
    rows = iter(sorted(
        events,
        key=lambda event: (
            int(event.ts_init), str(event.data.product_ref), str(event.data.column),
        ),
    )) if ordered_events else iter(events)
    previous: dict[tuple[str, str], int] = {}
    byte_count = 0
    count = 0
    first_available = None
    last_available = None
    last_order_key = None
    batch = []
    files = []
    path = Path(root).resolve()
    path.mkdir(parents=True, exist_ok=True)
    catalog = ParquetDataCatalog(str(path))
    for event in rows:
        data_type = getattr(event, "data_type", None)
        payload = getattr(event, "data", None)
        if getattr(data_type, "type_name", None) != "FactorTermCurveSnapshot":
            raise ValueError("term-curve input contains a different custom-data type")
        if payload is None or getattr(payload, "schema_version", None) != 1:
            raise ValueError("term-curve input has an unsupported payload schema")
        key = (str(payload.product_ref), str(payload.column))
        available_at = int(event.ts_init)
        if available_at <= previous.get(key, -1):
            raise ValueError("term-curve snapshots must be strictly ordered per product/column")
        previous[key] = available_at
        order_key = (available_at, key[0], key[1])
        if not ordered_events and last_order_key is not None and order_key < last_order_key:
            raise ValueError("term-curve event stream is not ordered by availability/product/column")
        last_order_key = order_key
        byte_count += (
            len(str(payload.days_to_maturity_json).encode("utf-8"))
            + len(str(payload.values_json).encode("utf-8"))
        )
        if byte_count > 256 * 1024 * 1024:
            raise ValueError("term-curve catalog exceeds the 256 MiB byte budget")
        count += 1
        if count > 100_000:
            raise ValueError("term-curve snapshots exceed the 100,000 event budget")
        first_available = available_at if first_available is None else min(first_available, available_at)
        last_available = available_at if last_available is None else max(last_available, available_at)
        batch.append(event)
        if len(batch) >= 512:
            catalog.write_custom_data(batch)
            batch.clear()
    if batch:
        catalog.write_custom_data(batch)
        batch.clear()
    if count == 0:
        raise ValueError("term-curve catalog needs at least one snapshot")
    files = sorted(item for item in path.rglob("*.parquet") if item.is_file())
    if not files:
        raise ValueError("term-curve catalog writer produced no Parquet files")
    catalog_files = [
        {
            "path": item.relative_to(path).as_posix(),
            "type_name": "FactorTermCurveSnapshot",
            "bytes": item.stat().st_size,
            "sha256": _sha256_file(item),
        }
        for item in files
    ]
    return {
        "root": path,
        "receipt": {"catalog_files": catalog_files},
        "type_name": "FactorTermCurveSnapshot",
        "count": count,
        "first_available_ns": first_available,
        "last_available_ns": last_available,
    }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
