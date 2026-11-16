import gzip
import hashlib
import io

import pandas as pd
import pytest

from tests.benchmarks.native_report_verification import verify_report_attachments


class _BoundedResponse(io.BytesIO):
    def read(self, size=-1):
        assert 0 <= size <= 64 * 1024
        return super().read(size)

    def readinto(self, buffer):
        assert len(buffer) <= 64 * 1024
        return super().readinto(buffer)


@pytest.mark.parametrize("fault", [None, "hash", "signal_in_fill"])
def test_receipt_and_gzip_ledgers_are_streamed_once(fault):
    instrument = "SIG.CFFEX" if fault == "signal_in_fill" else "T2403.CFFEX"
    payloads = {
        "tearsheet.html": b"html" * 100_000,
        "orders.csv": b"order_id\n1\n",
        "fills.csv.gz": gzip.compress(f"instrument_id,ts_event\n{instrument},2026-01-05T01:00:00Z\n".encode()),
        "positions.csv.gz": gzip.compress(b"ts_closed\n2026-01-05T01:00:00Z\n"),
        "account.csv": b"account\nCFFEX\n",
        "nautilus_receipt.json": b"{}",
    }
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()}
    attachments = {name: digest + "." + name.rsplit(".", 1)[-1] for name, digest in hashes.items()}
    result = {"reports": {"artifacts": [
        {"name": name, "sha256": digest}
        for name, digest in hashes.items() if name != "nautilus_receipt.json"
    ]}}
    if fault == "hash":
        payloads["tearsheet.html"] += b"changed"
    by_hash = {stored: payloads[name] for name, stored in attachments.items()}
    seen = set()

    def open_attachment(stored):
        assert stored not in seen
        seen.add(stored)
        return _BoundedResponse(by_hash[stored])

    kwargs = {
        "expected_live_positions": 0,
        "minimum_fill_ns": pd.Timestamp("2026-01-05T01:00:00Z").value,
        "receipt_sha256": hashes["nautilus_receipt.json"],
        "allowed_fill_instruments": {"T2403.CFFEX"},
    }
    if fault:
        expected = "tearsheet.html content hash changed" if fault == "hash" else "outside the frozen listed-contract"
        with pytest.raises(AssertionError, match=expected):
            verify_report_attachments(attachments, result, open_attachment, **kwargs)
    else:
        assert verify_report_attachments(attachments, result, open_attachment, **kwargs) == 1
        assert seen == set(attachments.values())
