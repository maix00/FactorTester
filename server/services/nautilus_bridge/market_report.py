"""Bounded display projection of the exact, verified physical replay tapes."""

from __future__ import annotations

import json
from pathlib import Path

from server.jobs.report_outputs.native_backtest import MARKET_BARS_MANIFEST

from .report_files import BoundedTextWriter

_COLUMNS = ("ts_init", "ts_event", "open", "high", "low", "close", "volume")
# Bound each native Arrow display query to at most 10,080 minute slots.
_WINDOW_NS = 7 * 86_400_000_000_000


def _write_stream(path: Path, catalog, receipt: dict, budget: int) -> None:
    import pyarrow as pa
    from pyarrow import compute as pc, csv
    from nautilus_trader.model import NautilusDataType

    first = int(receipt["first_available_ns"])
    last = int(receipt["last_available_ns"])
    written = 0
    previous = first - 1
    with BoundedTextWriter(path, budget) as output:
        output.write(",".join(_COLUMNS) + "\n")
        for start in range(first, last + 1, _WINDOW_NS):
            end = min(last, start + _WINDOW_NS - 1)
            ipc = catalog.query_data_arrow_bytes(
                NautilusDataType.Bar, identifiers=[receipt["bar_type"]], start=start, end=end,
            )
            with pa.ipc.open_stream(ipc) as reader:
                table = reader.read_all().select(_COLUMNS)
            if not table.num_rows:
                continue
            for field in ("ts_init", "ts_event"):
                position = table.schema.get_field_index(field)
                table = table.set_column(position, field, table[field].cast(pa.int64()))
            # Native queries can return separate sorted batches for multiple Parquet files.
            table = table.sort_by([("ts_init", "ascending")])
            clock = table["ts_init"]
            earliest = clock[0].as_py()
            if (not written and earliest != first) or earliest <= previous or (
                len(clock) > 1 and not pc.all(pc.greater(clock.slice(1), clock.slice(0, len(clock) - 1))).as_py()
            ):
                raise ValueError("physical replay display clock is not strictly increasing")
            previous = clock[-1].as_py()
            written += table.num_rows
            buffer = pa.BufferOutputStream()
            csv.write_csv(table, buffer, write_options=csv.WriteOptions(include_header=False))
            output.write(buffer.getvalue().to_pybytes().decode("ascii"))
    if written != receipt["selected_count"] or previous != last:
        raise ValueError("market display rows differ from the frozen replay receipt")


def write_market_bars_report(
    directory: Path, catalogs, *, market_inputs_sha256: str, max_bytes: int,
) -> list[Path]:
    """Archive one compressed display stream for each physical execution instrument."""
    paths: list[Path] = []
    series = []
    remaining = max_bytes
    for _folder, catalog, receipt, instrument in sorted(catalogs, key=lambda row: str(row[3].id)):
        if not receipt.get("contract_uid"):
            raise ValueError("market display requires physical contract catalogs")
        name = f"market_bars-{len(series):04}.csv.gz"
        path = directory / name
        if remaining <= 0:
            raise ValueError("market display exceeds the compressed byte budget")
        _write_stream(path, catalog, receipt, remaining)
        remaining -= path.stat().st_size
        paths.append(path)
        series.append({
            "artifact": name, "instrument_id": str(instrument.id),
            "bar_type": receipt["bar_type"], "count": receipt["selected_count"],
            **{key: str(receipt.get(key) or "") for key in (
                "bundle_id", "bundle_version", "member_id", "source_manager_id", "source_node_id",
            )},
        })
    if not series:
        raise ValueError("market display requires frozen physical replay inputs")
    manifest = directory / MARKET_BARS_MANIFEST
    body = json.dumps({
        "schema_version": 1, "clock": "ts_init", "timestamp_unit": "ns",
        "market_inputs_sha256": market_inputs_sha256, "series": series,
    }, sort_keys=True, ensure_ascii=False).encode() + b"\n"
    if len(body) > remaining:
        raise ValueError("market display exceeds the compressed byte budget")
    manifest.write_bytes(body)
    return [manifest, *paths]
