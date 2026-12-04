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
        {"name": "account.csv"},
    ]) == {"orders": "orders.csv.gz", "fills": "fills.csv", "events": "order_events.csv"}


def test_cli_reads_retained_native_account_events_by_account_and_currency(monkeypatch):
    import json

    from click.testing import CliRunner
    from tools.cli.app import cli
    from tools.cli.commands import job_account

    name = "account.csv.gz"
    client = LedgerClient({name: gzip.compress(
        b",total,locked,free,currency,account_id\n"
        b"2024-01-02,1000.01,0,1000.01,CNY,CFFEX-001\n"
        b"2024-01-02,100,0,100,USD,SHFE-001\n"
        b"2024-01-03,1000.01,20.01,980.00,CNY,CFFEX-001\n"
    )})
    monkeypatch.setattr(client, "list_job_artifacts", lambda _: [
        {"name": "account.csv", "state": "deleted"}, {"name": name},
    ], raising=False)
    monkeypatch.setattr(job_account, "client_from_config", lambda: client)
    runner = CliRunner()
    args = ["job", "account", "job", "--account", "CFFEX-001", "--currency", "cny", "--limit", "1", "--json"]
    first = runner.invoke(cli, args)
    assert first.exit_code == 0, first.output
    assert json.loads(first.output)["next_offset"] == 1
    second = runner.invoke(cli, [*args, "--offset", "1"])
    assert second.exit_code == 0, second.output
    result = json.loads(second.output)
    assert result["accounts"] == [{
        "ts_event": "2024-01-03", "total": "1000.01", "locked": "20.01",
        "free": "980.00", "currency": "CNY", "account_id": "CFFEX-001",
    }]
    assert result["next_offset"] is None
    assert not any(path.exists() for path in client.paths)

    monkeypatch.setattr(client, "list_job_artifacts", lambda _: [{"name": name, "state": "deleted"}])
    missing = runner.invoke(cli, ["job", "account", "job"])
    assert missing.exit_code == 1
    assert "--output backtest_account" in missing.output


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


def test_cli_prefers_native_ledgers_and_joins_exact_order_across_outputs(monkeypatch):
    import json

    from click.testing import CliRunner
    from tools.cli.app import cli
    from tools.cli.commands import job_orders

    client = LedgerClient({
        "orders.csv": b"client_order_id,strategy_id,status\nO1,A,FILLED\nO10,A,ACCEPTED\nO2,B,REJECTED\n",
        "fills.csv.gz": gzip.compress(b"client_order_id,trade_id,last_px\nO1,F1,99.123456789012\nO10,F10,12.1\n"),
        "order_events.csv": b"client_order_id,sequence,type\nO1,0,OrderInitialized\nO1,1,OrderFilled\n",
    })
    monkeypatch.setattr(client, "list_job_artifacts", lambda _: [
        *({"name": name} for name in client.artifacts), {"name": "order_audit"},
    ], raising=False)
    monkeypatch.setattr(job_orders, "client_from_config", lambda: client)
    runner = CliRunner()

    response = runner.invoke(cli, ["job", "orders", "job", "--json", "--strategy", "A", "--limit", "1"])
    assert response.exit_code == 0, response.output
    result = json.loads(response.output)
    assert [row["client_order_id"] for row in result["orders"]] == ["O1"]
    assert result["next_offset"] == 1

    response = runner.invoke(cli, ["job", "order", "job", "O1", "--json", "--limit", "1"])
    assert response.exit_code == 0, response.output
    result = json.loads(response.output)
    assert result["client_order_id"] == "O1"
    assert [row["trade_id"] for row in result["ledgers"]["fills"]] == ["F1"]
    assert result["ledgers"]["fills"][0]["last_px"] == "99.123456789012"
    assert result["next_offsets"] == {"orders": None, "fills": None, "events": 1}
    assert not any(path.exists() for path in client.paths)


def test_cli_does_not_treat_missing_native_orders_as_historical_audit(monkeypatch):
    from click.testing import CliRunner
    from tools.cli.app import cli
    from tools.cli.commands import job_orders

    client = LedgerClient({})
    monkeypatch.setattr(client, "list_job_artifacts", lambda _: [
        {"name": "orders.csv", "state": "deleted"},
        {"name": "order_audit", "state": "deleted"},
    ], raising=False)
    monkeypatch.setattr(job_orders, "client_from_config", lambda: client)

    response = CliRunner().invoke(cli, ["job", "orders", "job"])
    assert response.exit_code == 1
    assert "--output backtest_orders" in response.output
    assert not client.paths
