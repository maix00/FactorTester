"""Export NautilusTrader's own post-run reports as bounded Job artifacts."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import os
import shutil
import tempfile
from importlib import metadata
from pathlib import Path
from typing import Any

_REPORT_METHODS = {
    "orders.csv": "generate_orders_report",
    "fills.csv": "generate_fills_report",
    "positions.csv": "generate_positions_report",
}
_EXECUTION_ORDER_FIELDS = (
    "client_order_id", "trader_id", "strategy_id", "instrument_id", "side",
    "type", "quantity", "status", "time_in_force", "is_reduce_only",
    "is_quote_quantity", "filled_qty", "ts_init", "ts_last", "position_id",
)
_EXECUTION_FILL_FIELDS = (
    "client_order_id", "trader_id", "strategy_id", "instrument_id",
    "order_side", "order_type", "last_qty", "last_px", "position_id",
    "ts_event", "ts_init", "commission",
)


class _ReportByteLimit(ValueError):
    pass


class _BoundedFile:
    def __init__(self, path: Path, max_bytes: int):
        self.path = path
        self.file = path.open("wb")
        self.max_bytes = max_bytes
        self.written = 0

    def write(self, data: bytes) -> int:
        if self.written + len(data) > self.max_bytes:
            raise _ReportByteLimit(
                f"Nautilus execution report {self.path.name} exceeds {self.max_bytes} bytes"
            )
        self.file.write(data)
        self.written += len(data)
        return len(data)

    def flush(self) -> None:
        self.file.flush()


class _BoundedTextWriter:
    """Write UTF-8 CSV, optionally rolling over to a bounded gzip artifact."""

    encoding = "utf-8"

    def __init__(self, path: Path, max_bytes: int, *, compress_on_limit: bool = False):
        self._target = _BoundedFile(path, max_bytes)
        self._compress_on_limit = compress_on_limit
        self._compressed: gzip.GzipFile | None = None

    @property
    def path(self) -> Path:
        return self._target.path

    @property
    def closed(self) -> bool:
        return self._target.file.closed

    def writable(self) -> bool:
        return not self.closed

    def write(self, value: str) -> int:
        if not isinstance(value, str):
            raise TypeError("report writer accepts text only")
        encoded = value.encode(self.encoding)
        if self._compressed is not None:
            self._compressed.write(encoded)
        else:
            try:
                self._target.write(encoded)
            except _ReportByteLimit:
                if not self._compress_on_limit:
                    raise
                self._rollover()
                self._compressed.write(encoded)
        return len(value)

    def _rollover(self) -> None:
        raw_path = self.path
        self._target.file.close()
        self._target = _BoundedFile(raw_path.with_suffix(".csv.gz"), self._target.max_bytes)
        self._compressed = gzip.GzipFile(
            filename="", mode="wb", fileobj=self._target, mtime=0, compresslevel=1,
        )
        with raw_path.open("rb") as source:
            shutil.copyfileobj(source, self._compressed, length=1024 * 1024)
        raw_path.unlink()

    def flush(self) -> None:
        if self._compressed is not None:
            self._compressed.flush()
        self._target.file.flush()

    def close(self) -> None:
        try:
            if self._compressed is not None and not self._compressed.closed:
                self._compressed.close()
        finally:
            self._target.file.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


def _record(path: Path) -> dict[str, object]:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"name": path.name, "size_bytes": path.stat().st_size,
            "sha256": digest.hexdigest()}


def _ordered_execution_orders(cache: Any) -> list[tuple[int, Any]]:
    """Keep only order timestamps and IDs while preparing chronological output."""
    order_index = []
    for client_order_id in cache.client_order_ids():
        order = cache.order(client_order_id)
        if order is None:
            raise RuntimeError("Nautilus cache lost an order while exporting")
        order_index.append((int(order.ts_init), client_order_id))
        del order

    if len(order_index) != cache.orders_total_count():
        raise RuntimeError("Nautilus cache order index changed during report export")
    # Cache ID iteration is unspecified. Match Cache.orders()' deterministic
    # ClientOrderId tie-break so equal-time output remains identical across runs.
    order_index.sort(key=lambda item: (item[0], str(item[1])))
    return order_index


def export_backtest_reports(
    engine: Any,
    destination: Path,
    *,
    venue: Any,
    max_artifact_bytes: int = 32 * 1024 * 1024,
    performance_window: dict | None = None,
) -> dict[str, object]:
    """Write a native tearsheet and reports after a completed backtest.

    The caller owns a fresh, private Job artifact directory and runs this
    function in an isolated worker with a hard memory limit.  The receipt is
    published with the artifacts: a partial export must never be presented
    as complete. ``venue`` is mandatory because NautilusTrader's account
    report requires a venue or account ID.
    This does not turn NautilusTrader's HTML into trusted Manager UI code.
    """
    if max_artifact_bytes <= 0:
        raise ValueError("max_artifact_bytes must be positive")
    if venue is None:
        raise ValueError("venue is required for account and margin history")
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError("Nautilus report destination already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)

    # Lazily importing the optional visualization dependency keeps ordinary
    # Manager and business-port startup independent of pandas/Plotly.
    from nautilus_trader.analysis import create_tearsheet

    with tempfile.TemporaryDirectory(prefix=".nautilus-", dir=destination.parent) as raw:
        staging = Path(raw)
        html = staging / "tearsheet.html"
        if performance_window is None:
            create_tearsheet(engine=engine, output_path=str(html))
        else:
            _create_windowed_tearsheet(engine,html,performance_window)
        if not html.is_file() or html.stat().st_size == 0:
            raise RuntimeError("NautilusTrader did not produce a tearsheet")
        if html.stat().st_size > max_artifact_bytes:
            raise ValueError("Nautilus tearsheet exceeds the per-artifact limit")

        files = [html]
        for name, method_name in _REPORT_METHODS.items():
            with _BoundedTextWriter(staging / name, max_artifact_bytes, compress_on_limit=True) as sink:
                getattr(engine, method_name)().to_csv(sink)
            files.append(sink.path)
        with _BoundedTextWriter(staging / "account.csv", max_artifact_bytes, compress_on_limit=True) as sink:
            engine.generate_account_report(venue=venue).to_csv(sink)
        files.append(sink.path)

        if any(not path.is_file() for path in files):
            raise RuntimeError("NautilusTrader did not produce all reports")
        if any(path.stat().st_size > max_artifact_bytes for path in files):
            raise ValueError("Nautilus report exceeds the per-artifact limit")
        receipt: dict[str, object] = {
            "engine": "nautilus_trader",
            "engine_version": metadata.version("nautilus_trader"),
            "performance_window": performance_window,
            "artifacts": [_record(path) for path in files],
        }
        receipt_path = staging / "nautilus_receipt.json"
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        if receipt_path.stat().st_size > max_artifact_bytes:
            raise ValueError("Nautilus receipt exceeds the per-artifact limit")
        # A single directory rename keeps the receipt and its checksummed
        # files visible together to Job readers.
        os.replace(staging, destination)
        return receipt


def export_execution_reports(
    engine: Any,
    destination: Path,
    *,
    max_artifact_bytes: int = 64 * 1024 * 1024,
) -> dict[str, object]:
    """Write bounded, compact Nautilus order/fill ledgers for acceptance runs.

    Policy and engine acceptance needs the exact native orders and fills, not
    full-history position/account projections or a chart-heavy tearsheet. The
    native model objects are serialized one at a time; this avoids materializing
    full-history pandas DataFrames. The staging directory is renamed only after
    every bounded artifact and its receipt are complete.
    """
    if max_artifact_bytes <= 0:
        raise ValueError("max_artifact_bytes must be positive")
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError("Nautilus report destination already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".nautilus-execution-", dir=destination.parent) as raw:
        staging = Path(raw)
        cache = engine.cache
        order_index = _ordered_execution_orders(cache)
        order_event_count = 0
        with (
            _BoundedTextWriter(
                staging / "orders.csv", max_artifact_bytes,
            ) as order_output,
            _BoundedTextWriter(
                staging / "fills.csv", max_artifact_bytes,
            ) as fill_output,
        ):
            order_writer = csv.DictWriter(
                order_output, fieldnames=_EXECUTION_ORDER_FIELDS,
            )
            fill_writer = csv.DictWriter(
                fill_output, fieldnames=_EXECUTION_FILL_FIELDS,
            )
            order_writer.writeheader()
            fill_writer.writeheader()
            for _timestamp, client_order_id in order_index:
                order = cache.order(client_order_id)
                if order is None:
                    raise RuntimeError("Nautilus cache lost an order while exporting")
                record = order.to_dict()
                order_writer.writerow({
                    key: record.get(key) for key in _EXECUTION_ORDER_FIELDS
                })
                del record
                for event in order.events():
                    order_event_count += 1
                    record = event.to_dict()
                    if record.get("type") == "OrderFilled":
                        fill_writer.writerow({
                            key: record.get(key) for key in _EXECUTION_FILL_FIELDS
                        })
                    del record, event
                del order
        del order_index

        files = [staging / "orders.csv", staging / "fills.csv"]
        if any(not path.is_file() for path in files):
            raise RuntimeError("NautilusTrader did not produce both execution reports")
        if any(path.stat().st_size > max_artifact_bytes for path in files):
            raise ValueError("Nautilus execution report exceeds the per-artifact limit")
        receipt: dict[str, object] = {
            "engine": "nautilus_trader",
            "engine_version": metadata.version("nautilus_trader"),
            "format": "execution-ledger-v1",
            "order_event_count": order_event_count,
            "artifacts": [_record(path) for path in files],
        }
        receipt_path = staging / "nautilus_receipt.json"
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        if receipt_path.stat().st_size > max_artifact_bytes:
            raise ValueError("Nautilus execution receipt exceeds the per-artifact limit")
        os.replace(staging, destination)
        return receipt


def _create_windowed_tearsheet(engine,path,window):
    """Use Nautilus returns/statistics, restricted to the formal period.

    Raw CSVs remain complete audit records. The pinned native returns resolver
    is reused; no second finance calculator or replay is introduced.
    """
    import pandas as pd
    from nautilus_trader.analysis import create_tearsheet_from_stats
    import nautilus_trader.analysis as analysis
    from nautilus_trader.analysis.tearsheet import _resolve_tearsheet_returns
    result=engine.get_result();eligible=window['performance_eligible']
    returns=_resolve_tearsheet_returns(engine) if eligible else pd.Series(dtype=float)
    start=pd.Timestamp(window['performance_start_ns'],unit='ns',tz='UTC')
    end=pd.Timestamp(window['performance_end_ns'],unit='ns',tz='UTC')
    if not returns.empty:
        returns.index=pd.to_datetime(returns.index,utc=True)
        returns=returns.loc[(returns.index>=start.normalize()) & (returns.index<=end)]
    raw={int(t.value):float(value) for t,value in returns.items()}
    stats={}
    if eligible:
        for name in ("ReturnsVolatility","ReturnsSkewness","ReturnsKurtosis","ReturnsAverage","ReturnsAverageLoss","ReturnsAverageWin","SharpeRatio","SortinoRatio","TailRatio","ProfitFactor","RiskReturnRatio","MaxDrawdown"):
            statistic=getattr(analysis,name)()
            value=statistic.calculate_from_returns(raw)
            if value is not None:stats[statistic.name]=value
    create_tearsheet_from_stats(stats_pnls=dict(result.stats_pnls) if eligible else {},
        stats_returns=stats,stats_general=dict(result.stats_general) if eligible else {},
        returns=returns,output_path=str(path),engine=engine,
        title='NautilusTrader · formal performance' if eligible else 'Diagnostic only · warmup disabled · no formal performance',
        run_info={'Performance start':start.isoformat(),'Performance end':end.isoformat(),
                  'Warmup mode':window['settings']['mode'],'Performance eligible':str(eligible)})
