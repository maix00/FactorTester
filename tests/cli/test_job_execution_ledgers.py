from __future__ import annotations

import gzip

import pytest

from tools.cli.job_execution_ledgers import execution_ledger_page, retained_execution_ledgers


class LedgerClient:
    def __init__(self, artifacts):
        self.artifacts = artifacts
        self.paths = []

    def job_artifact_to_path(self, job_id, name, path):
        assert job_id == "job"
        self.paths.append(path)
        path.write_bytes(self.artifacts[name])


def test_active_native_ledgers_use_one_retained_variant_per_kind():
    assert retained_execution_ledgers([
        {"name": "orders.csv", "state": "deleted"},
        {"name": "orders.csv.gz"},
        {"name": "fills.csv", "state": "active"},
        {"name": "fills.csv.gz", "state": "active"},
        {"name": "order_events.csv"},
        {"name": "order_audit"},
    ]) == {"orders": "orders.csv.gz", "fills": "fills.csv", "events": "order_events.csv"}


def test_execution_ledger_filters_before_paginating_and_preserves_decimal_precision():
    name = "fills.csv.gz"
    csv = b"client_order_id,strategy_id,last_px,trade_id\nO10,A,123.456789012345,F1\nO11,B,9,F2\nO10,A,7,F3\n"
    client = LedgerClient({name: gzip.compress(csv)})
    first = execution_ledger_page(client, "job", name, order="O10", strategy="A", limit=1)
    assert first.rows[0]["last_px"] == "123.456789012345"
    assert first.next_offset == 1
    second = execution_ledger_page(client, "job", name, order="O10", strategy="A", offset=1, limit=1)
    assert second.rows[0]["trade_id"] == "F3"
    assert second.next_offset is None
    assert not any(path.exists() for path in client.paths)


@pytest.mark.parametrize("body", [b'', b'""\n', b'client_order_id,strategy_id\n'])
def test_empty_native_ledgers_are_valid(body):
    client = LedgerClient({"orders.csv": body})
    page = execution_ledger_page(client, "job", "orders.csv", limit=10)
    assert page.rows == []
    assert page.next_offset is None


def test_bad_ledger_rows_fail_and_temporary_download_is_cleaned():
    client = LedgerClient({"orders.csv": b"client_order_id,strategy_id\nO10,A,extra\n"})
    with pytest.raises(ValueError, match="malformed ledger row"):
        execution_ledger_page(client, "job", "orders.csv", limit=10)
    assert not client.paths[0].exists()
