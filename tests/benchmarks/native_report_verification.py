"""Bounded streaming checks for the native worker's CouchDB attachments."""

from __future__ import annotations

from dataclasses import dataclass
import csv
import gzip
import hashlib
import io


import orjson


FILL_IDENTITY_FIELDS = (
    "instrument_id", "order_side", "last_qty", "last_px", "commission", "ts_event",
)
READ_BYTES = 64 * 1024

REPORT_FILES = frozenset({
    "tearsheet.html", "orders.csv", "fills.csv", "positions.csv", "account.csv",
})


@dataclass(frozen=True)
class ReportVerification:
    closed_positions: int | None
    fills_sha256: str | None
    fill_columns: tuple[str, ...]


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
    allowed_fill_instruments=None, compare_fills=False,
) -> ReportVerification:
    import pandas as pd

    files = {name.removesuffix(".gz"): name for name in attachments}
    expected_hashes = {
        item["name"]: item["sha256"] for item in result["reports"]["artifacts"]
    }
    expected_hashes["nautilus_receipt.json"] = receipt_sha256
    assert attachments.keys() == expected_hashes.keys(), "CouchDB attachments differ from the Job receipt"
    assert REPORT_FILES <= files.keys(), "CouchDB report is missing selected outputs"

    closed_positions = None
    fill_digest = None
    fill_columns = ()
    for name, stored in attachments.items():
        expected_hash = expected_hashes[name]
        assert stored.split(".", 1)[0] == expected_hash, f"{name} has a different Job hash"
        with open_attachment(stored) as response:
            reader = _HashingReader(response)
            with io.BufferedReader(reader) as raw:
                logical = name.removesuffix(".gz")
                if logical == "positions.csv" and expected_live_positions is not None:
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
                    or allowed_fill_instruments is not None or compare_fills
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
                            if allowed_fill_instruments is not None:
                                assert row.get("instrument_id") in allowed_fill_instruments, (
                                    "fill instrument is outside the frozen listed-contract routes"
                                )
                            if minimum_fill_ns is not None or strictly_after_ns is not None:
                                timestamp = pd.Timestamp(row["ts_event"]).value
                                assert minimum_fill_ns is None or timestamp >= minimum_fill_ns
                                assert strictly_after_ns is None or timestamp > strictly_after_ns
                    if allowed_fill_instruments is not None or compare_fills:
                        assert count > 0, "routed T/TL acceptance requires at least one fill"
                    if digest is not None:
                        digest.update(b"]")
                        fill_digest = digest.hexdigest()
                else:
                    for _ in iter(lambda: raw.read(READ_BYTES), b""):
                        pass
            assert reader.digest.hexdigest() == expected_hash, f"{name} content hash changed"
    return ReportVerification(closed_positions, fill_digest, fill_columns)
