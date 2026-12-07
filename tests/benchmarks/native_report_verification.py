"""Bounded streaming checks for the native worker's CouchDB attachments."""

from __future__ import annotations

from dataclasses import dataclass
import csv
import gzip
import hashlib
import io
import math


import orjson


FILL_IDENTITY_FIELDS = (
    "instrument_id", "strategy_id", "account_id", "order_side",
    "last_qty", "last_px", "commission", "ts_event",
)
_ORDER_REQUIRED_FIELDS = frozenset({"instrument_id", "strategy_id", "side", "quantity", "status", "ts_init"})
_ORDER_GENERATED_FIELDS = frozenset({"event_id", "init_id", "order_id", "client_order_id", "venue_order_id"})
READ_BYTES = 64 * 1024

REPORT_FILES = frozenset({
    "tearsheet.html", "orders.csv", "fills.csv", "positions.csv", "account.csv",
})


def summarize_portfolio_equity(stream) -> dict:
    """Validate native snapshot coverage and record an exact byte digest."""
    limit = 32 * 1024**2
    body = bytearray()
    for chunk in iter(lambda: stream.read(READ_BYTES), b""):
        if len(body) + len(chunk) > limit:
            raise ValueError("portfolio equity exceeds the native report byte budget")
        body.extend(chunk)
    report = orjson.loads(body)
    if report.get("artifact_kind") != "nautilus_portfolio_equity" or report.get("schema_version") != 1:
        raise ValueError("unsupported native portfolio equity report")
    accounts = {}
    for curve in report["series"]:
        label, currency = curve.get("label"), curve.get("currency")
        if not label or label in accounts or not currency:
            raise ValueError("portfolio equity requires distinct accounts with a reported currency")
        timestamps, values, drawdowns, worst = (
            curve[field] for field in ("timestamps", "values", "drawdown", "max_drawdown")
        )
        if not timestamps or len(set(timestamps)) != len(timestamps):
            raise ValueError("portfolio equity timestamps are empty or duplicate")
        marks = 0
        peak = None
        worst_drawdown = 0.0
        for _, value, drawdown, max_drawdown in zip(timestamps, values, drawdowns, worst, strict=True):
            if value is None:
                if drawdown is not None or max_drawdown is not None:
                    raise ValueError("unpriced equity observation contains a drawdown")
                continue
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("portfolio equity contains invalid marks")
            peak = value if peak is None else max(peak, value)
            if peak > 0:
                expected = (value - peak) / peak
                worst_drawdown = min(worst_drawdown, expected)
                if drawdown != expected or max_drawdown != worst_drawdown:
                    raise ValueError("portfolio equity drawdown disagrees with the marked curve")
            elif drawdown is not None or max_drawdown is not None:
                raise ValueError("portfolio equity drawdown requires a positive peak")
            marks += 1
        if not marks:
            raise ValueError("portfolio equity account has no usable marks")
        accounts[label] = {
            "currency": currency, "observations": len(timestamps), "priced": marks,
            "first": timestamps[0], "last": timestamps[-1],
        }
    if not accounts:
        raise ValueError("portfolio equity report has no usable accounts")
    return {"sha256": hashlib.sha256(body).hexdigest(), "accounts": accounts}


@dataclass(frozen=True)
class ReportVerification:
    closed_positions: int | None
    fills_sha256: str | None
    fill_columns: tuple[str, ...]
    portfolio_equity: dict | None
    orders_sha256: str | None


class _HashingReader(io.RawIOBase):
    def __init__(self, source):
        self.source = source
        self.digest = hashlib.sha256()

    def readable(self):
        return True

    def readinto(self, buffer):
        limited = memoryview(buffer)[:READ_BYTES]
        size = self.source.readinto(limited)
        if size:
            self.digest.update(limited[:size])
        return size


def verify_report_attachments(
    attachments, result, open_attachment, *, receipt_sha256,
    expected_live_positions=None, minimum_fill_ns=None, strictly_after_ns=None,
    allowed_fill_instruments=None, final_trading_end_ns=None, compare_fills=False, compare_orders=False,
    require_portfolio_equity=False,
) -> ReportVerification:
    import pandas as pd

    files = {name.removesuffix(".gz"): name for name in attachments}
    expected_hashes = {
        item["name"]: item["sha256"] for item in result["reports"]["artifacts"]
    }
    expected_hashes["nautilus_receipt.json"] = receipt_sha256
    assert attachments.keys() == expected_hashes.keys(), "CouchDB attachments differ from the Job receipt"
    required = REPORT_FILES | {"portfolio_equity.json"} if require_portfolio_equity else REPORT_FILES
    assert required <= files.keys(), "CouchDB report is missing selected outputs"

    closed_positions = None
    fill_digest = None
    fill_columns = ()
    portfolio_equity = None
    order_digest = None
    for name, stored in attachments.items():
        expected_hash = expected_hashes[name]
        assert stored.split(".", 1)[0] == expected_hash, f"{name} has a different Job hash"
        with open_attachment(stored) as response:
            reader = _HashingReader(response)
            with io.BufferedReader(reader) as raw:
                logical = name.removesuffix(".gz")
                if name == "portfolio_equity.json":
                    portfolio_equity = summarize_portfolio_equity(raw)
                elif logical == "orders.csv" and compare_orders:
                    decoded = gzip.GzipFile(fileobj=raw) if name.endswith(".gz") else raw
                    digest = hashlib.sha256()
                    count = 0
                    with io.TextIOWrapper(decoded, encoding="utf-8", newline="") as text:
                        rows = csv.DictReader(text)
                        assert _ORDER_REQUIRED_FIELDS <= set(rows.fieldnames or ()), (
                            "order comparison requires all native order fields"
                        )
                        for count, row in enumerate(rows, start=1):
                            digest.update(orjson.dumps({
                                key: value for key, value in row.items()
                                if key not in _ORDER_GENERATED_FIELDS
                            }, option=orjson.OPT_SORT_KEYS | orjson.OPT_APPEND_NEWLINE))
                    assert count == result["orders"], "order ledger count differs from the Job receipt"
                    order_digest = digest.hexdigest()
                elif logical == "positions.csv" and expected_live_positions is not None:
                    closed, opened = 0, 0
                    decoded = gzip.GzipFile(fileobj=raw) if name.endswith(".gz") else raw
                    with io.TextIOWrapper(decoded, encoding="utf-8", newline="") as text:
                        for row in csv.DictReader(text):
                            if row["ts_closed"]:
                                closed += 1
                            else:
                                opened += 1
                    assert closed > 0, "target changes must close native HEDGING positions"
                    assert opened <= expected_live_positions
                    closed_positions = closed
                elif logical == "fills.csv" and (
                    minimum_fill_ns is not None or strictly_after_ns is not None
                    or allowed_fill_instruments is not None or final_trading_end_ns or compare_fills
                ):
                    decoded = gzip.GzipFile(fileobj=raw) if name.endswith(".gz") else raw
                    count = 0
                    digest = hashlib.sha256(b"[") if compare_fills else None
                    with io.TextIOWrapper(decoded, encoding="utf-8", newline="") as text:
                        rows = csv.DictReader(text)
                        if digest is not None:
                            fill_columns = tuple(rows.fieldnames or ())
                            assert set(FILL_IDENTITY_FIELDS) <= set(fill_columns), (
                                "fill comparison requires all native execution fields"
                            )
                        for row in rows:
                            if digest is not None:
                                if count:
                                    digest.update(b",")
                                digest.update(orjson.dumps([row[key] for key in FILL_IDENTITY_FIELDS]))
                            count += 1
                            instrument = row.get("instrument_id")
                            if allowed_fill_instruments is not None:
                                assert instrument in allowed_fill_instruments, (
                                    "fill instrument is outside the frozen listed-contract routes"
                                )
                            final_ns = final_trading_end_ns.get(instrument) if final_trading_end_ns else None
                            if minimum_fill_ns is not None or strictly_after_ns is not None or final_ns is not None:
                                timestamp = pd.Timestamp(row["ts_event"]).value
                                assert minimum_fill_ns is None or timestamp >= minimum_fill_ns
                                assert strictly_after_ns is None or timestamp > strictly_after_ns
                                assert final_ns is None or timestamp <= final_ns, (
                                    f"{instrument} fill after its final trading session"
                                )
                    if allowed_fill_instruments is not None or compare_fills:
                        assert count > 0, "routed T/TL acceptance requires at least one fill"
                    if digest is not None:
                        digest.update(b"]")
                        fill_digest = digest.hexdigest()
                else:
                    for _ in iter(lambda: raw.read(READ_BYTES), b""):
                        pass
            assert reader.digest.hexdigest() == expected_hash, f"{name} content hash changed"
    return ReportVerification(closed_positions, fill_digest, fill_columns, portfolio_equity, order_digest)
