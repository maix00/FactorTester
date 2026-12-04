import gzip
import hashlib
import io
import json

import orjson
import pandas as pd
import pytest

from server.jobs.assurance import canonical_hash
from tests.benchmarks.native_report_verification import (
    FILL_IDENTITY_FIELDS,
    verify_report_attachments,
)


class _BoundedResponse(io.BytesIO):
    def read(self, size=-1):
        assert 0 <= size <= 64 * 1024
        return super().read(size)

    def readinto(self, buffer):
        assert len(buffer) <= 64 * 1024
        return super().readinto(buffer)


@pytest.mark.parametrize("fault", [None, "hash", "signal_in_fill", "missing_equity", "expired_fill"])
def test_receipt_and_gzip_ledgers_are_streamed_once(fault):
    instrument = "SIG.CFFEX" if fault == "signal_in_fill" else "T2403.CFFEX"
    fills_csv = "\n".join((
        ",".join(FILL_IDENTITY_FIELDS),
        f"{instrument},Threshold-1,CFFEX-001,BUY,1,100,0,2026-01-05T01:00:00Z",
        f"{instrument},Threshold-1,CFFEX-001,SELL,1,101,0,2026-01-05T01:00:00Z",
        "",
    ))
    payloads = {
        "tearsheet.html": b"html" * 100_000,
        "orders.csv.gz": gzip.compress(
            b"client_order_id,instrument_id,strategy_id,side,quantity,status,ts_init\n"
            b"generated,T2403.CFFEX,Threshold-1,BUY,1,FILLED,1767574800000000000\n"
        ),
        "fills.csv.gz": gzip.compress(fills_csv.encode()),
        "positions.csv.gz": gzip.compress(b"ts_closed\n2026-01-05T01:00:00Z\n"),
        "account.csv": b"account\nCFFEX\n",
        "nautilus_receipt.json": b"{}",
    }
    if fault != "missing_equity":
        payloads["portfolio_equity.json"] = json.dumps({
            "artifact_kind": "nautilus_portfolio_equity", "schema_version": 1,
            "series": [{"label": "CFFEX-001", "currency": "CNY", "timestamps": ["a"],
                        "values": [100], "drawdown": [0], "max_drawdown": [0]}],
        }).encode()
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in payloads.items()}
    attachments = {name: digest + "." + name.rsplit(".", 1)[-1] for name, digest in hashes.items()}
    result = {"orders": 1, "reports": {"artifacts": [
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

    fill_ns = pd.Timestamp("2026-01-05T01:00:00Z").value
    kwargs = {
        "expected_live_positions": 0,
        "minimum_fill_ns": fill_ns,
        "final_trading_end_ns": {"T2403.CFFEX": fill_ns - (fault == "expired_fill")},
        "receipt_sha256": hashes["nautilus_receipt.json"],
        "allowed_fill_instruments": {"T2403.CFFEX"},
        "require_portfolio_equity": True,
    }
    if fault:
        expected = {
            "hash": "tearsheet.html content hash changed",
            "signal_in_fill": "outside the frozen listed-contract",
            "missing_equity": "missing selected outputs",
            "expired_fill": "fill after its final trading session",
        }[fault]
        with pytest.raises(AssertionError, match=expected):
            verify_report_attachments(attachments, result, open_attachment, **kwargs)
    else:
        verified = verify_report_attachments(
            attachments, result, open_attachment, compare_fills=True, compare_orders=True, **kwargs,
        )
        assert verified.portfolio_equity["sha256"] == hashes["portfolio_equity.json"]
        assert verified.portfolio_equity["accounts"]["CFFEX-001"]["priced"] == 1
        assert verified.closed_positions == 1
        assert verified.fill_columns == FILL_IDENTITY_FIELDS
        assert verified.fills_sha256 == canonical_hash([
            [instrument, "Threshold-1", "CFFEX-001", "BUY", "1", "100", "0", "2026-01-05T01:00:00Z"],
            [instrument, "Threshold-1", "CFFEX-001", "SELL", "1", "101", "0", "2026-01-05T01:00:00Z"],
        ])
        order = {"instrument_id": "T2403.CFFEX", "strategy_id": "Threshold-1", "side": "BUY",
                 "quantity": "1", "status": "FILLED", "ts_init": "1767574800000000000"}
        assert verified.orders_sha256 == hashlib.sha256(
            orjson.dumps(order, option=orjson.OPT_SORT_KEYS | orjson.OPT_APPEND_NEWLINE)
        ).hexdigest()
        assert seen == set(attachments.values())

def test_native_equity_verifies_exact_drawdowns_across_missing_marks():
    from tests.benchmarks.native_report_verification import summarize_portfolio_equity

    curve = {
        "label": "CFFEX-001", "currency": "CNY", "timestamps": ["a", "b", "c", "d"],
        "values": [100, 120, None, 114], "drawdown": [0, 0, None, -0.05],
        "max_drawdown": [0, 0, None, -0.05],
    }
    def stream():
        return io.BytesIO(json.dumps({
            "artifact_kind": "nautilus_portfolio_equity", "schema_version": 1, "series": [curve],
        }).encode())

    assert summarize_portfolio_equity(stream())["accounts"]["CFFEX-001"] == {
        "currency": "CNY", "observations": 4, "priced": 3, "first": "a", "last": "d",
    }
    curve["max_drawdown"][3] = -0.01
    with pytest.raises(ValueError, match="disagrees with the marked curve"):
        summarize_portfolio_equity(stream())
