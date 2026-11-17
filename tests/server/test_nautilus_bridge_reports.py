"""Contract checks for native NautilusTrader result publication."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
import sys
import types
from pathlib import Path

import pytest
from flask import Flask

from server.modules.nautilus_workbench import nautilus_workbench_bp
from server.services.nautilus_bridge import reports
from server.services.nautilus_bridge.version import NAUTILUS_VERSION


class _Report:
    def __init__(self, body: str):
        self.body = body

    def to_csv(self, path: Path, **kwargs) -> None:
        writer = getattr(path, "write", None)
        if writer is not None:
            writer(self.body)
        else:
            Path(path).write_text(self.body, encoding="utf-8")


class _Engine:
    def generate_orders_report(self):
        return _Report("id,status\n1,FILLED\n")

    def generate_fills_report(self):
        return _Report("id,commission\n1,2 CNY\n")

    def generate_positions_report(self):
        return _Report("id,pnl\n1,10 CNY\n")

    def generate_account_report(self, *, venue):
        assert venue == "CFFEX"
        return _Report("time,free,margins\n1,100,50\n")


def _stub_visualization(monkeypatch, *, html: str = "<html>native</html>"):
    analysis = types.ModuleType("nautilus_trader.analysis")

    def create_tearsheet(*, engine, output_path):
        assert isinstance(engine, _Engine)
        Path(output_path).write_text(html, encoding="utf-8")

    def write_order_ledgers(engine, orders, fills, *, events=None):
        assert events is None
        engine.generate_orders_report().to_csv(orders)
        engine.generate_fills_report().to_csv(fills)

    analysis.create_tearsheet = create_tearsheet
    monkeypatch.setattr(reports, "_write_turnover_report", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(reports, "write_order_ledgers", write_order_ledgers)
    monkeypatch.setattr(
        reports, "write_position_ledger",
        lambda engine, positions: engine.generate_positions_report().to_csv(positions),
    )
    monkeypatch.setattr(
        reports, "write_account_ledger",
        lambda engine, venue, account: engine.generate_account_report(venue=venue).to_csv(account),
    )
    monkeypatch.setitem(sys.modules, "nautilus_trader", types.ModuleType("nautilus_trader"))
    monkeypatch.setitem(sys.modules, "nautilus_trader.analysis", analysis)
    monkeypatch.setattr(reports.metadata, "version", lambda _: NAUTILUS_VERSION)


def test_native_reports_are_published_with_verified_receipt(tmp_path, monkeypatch):
    _stub_visualization(monkeypatch)
    output = tmp_path / "job" / "nautilus"

    receipt = reports.export_backtest_reports(
        _Engine(), output, venue="CFFEX",
        output_requests=frozenset({
            "backtest_report", "backtest_orders", "backtest_fills",
            "backtest_positions", "backtest_account",
        }),
    )

    assert receipt["engine_version"] == NAUTILUS_VERSION
    assert {item["name"] for item in receipt["artifacts"]} == {
        "tearsheet.html", "orders.csv", "fills.csv", "positions.csv", "account.csv"
    }
    assert json.loads((output / "nautilus_receipt.json").read_text()) == receipt
    for item in receipt["artifacts"]:
        body = (output / item["name"]).read_bytes()
        assert len(body) == item["size_bytes"]
        assert hashlib.sha256(body).hexdigest() == item["sha256"]
    assert "margins" in (output / "account.csv").read_text()


@pytest.mark.parametrize("eligible", [False, True])
def test_windowed_tearsheet_uses_native_statistics_only_for_formal_performance(
    tmp_path, monkeypatch, eligible,
):
    import pandas as pd
    from types import SimpleNamespace
    from nautilus_trader.analysis import tearsheet
    import nautilus_trader.analysis as analysis

    dates = pd.date_range("2026-01-01", periods=5, tz="UTC")
    returns = pd.Series([0.40, 0.10, -0.03, 0.01, -0.50], index=dates)
    captured = {}
    calls = []

    def get_result():
        calls.append("result")
        assert eligible
        return SimpleNamespace(stats_pnls={"CNY": {"PnL": 4.0}}, stats_general={})

    def resolve(_engine):
        calls.append("returns")
        assert eligible
        return returns.copy()

    monkeypatch.setattr(tearsheet, "_resolve_tearsheet_returns", resolve)
    monkeypatch.setattr(analysis, "create_tearsheet_from_stats", lambda **values: captured.update(values))
    engine = SimpleNamespace(get_result=get_result)
    segments = reports._create_windowed_tearsheet(engine, tmp_path / "tearsheet.html", {
        "performance_eligible": eligible,
        "performance_start_ns": dates[1].value,
        "performance_end_ns": dates[3].value,
        "settings": {"mode": "auto" if eligible else "disabled"},
    }, evaluation_split_date="2026-01-03")

    if eligible:
        assert calls == ["result", "returns"]
        pd.testing.assert_series_equal(captured["returns"], returns.iloc[1:4], check_freq=False)
        raw = {date.value: value for date, value in returns.iloc[1:4].items()}
        for metric in (analysis.SharpeRatio(), analysis.MaxDrawdown()):
            assert captured["stats_returns"][metric.name] == metric.calculate_from_returns(raw)
        assert segments["full"] == {"observations": 3, "statistics": captured["stats_returns"]}
        assert segments["in_sample"]["observations"] == 2
        assert segments["out_of_sample"]["observations"] == 1
        drawdown = analysis.MaxDrawdown()
        assert segments["in_sample"]["statistics"][drawdown.name] == drawdown.calculate_from_returns(
            {date.value: value for date, value in returns.iloc[1:3].items()},
        )
        assert captured["stats_pnls"] == {"CNY": {"PnL": 4.0}}
    else:
        assert not calls
        assert segments is None
        assert captured["returns"].empty
        assert captured["stats_pnls"] == captured["stats_returns"] == captured["stats_general"] == {}


def test_full_receipt_publishes_sample_analysis_alongside_unfiltered_ledgers(tmp_path, monkeypatch):
    _stub_visualization(monkeypatch)
    segments = {"full": {"observations": 2, "statistics": {"Max Drawdown": -0.01}}}

    def write_html(_engine, path, _window, *, evaluation_split_date):
        assert evaluation_split_date == "2026-01-03"
        path.write_text("<html>Native</html>", encoding="utf-8")
        return segments

    monkeypatch.setattr(reports, "_create_windowed_tearsheet", write_html)
    output = tmp_path / "reports"
    receipt = reports.export_backtest_reports(
        _Engine(), output, venue="CFFEX", performance_window={},
        evaluation_split_date="2026-01-03",
        output_requests=frozenset({
            "backtest_report", "backtest_orders", "backtest_fills",
            "backtest_positions", "backtest_account",
        }),
    )

    assert receipt["return_segments"] == segments
    assert receipt["evaluation_split_date"] == "2026-01-03"
    assert json.loads((output / "nautilus_receipt.json").read_text()) == receipt
    assert {item["name"] for item in receipt["artifacts"]} == {
        "tearsheet.html", "orders.csv", "fills.csv", "positions.csv", "account.csv",
    }


def test_failed_export_does_not_expose_partial_results(tmp_path, monkeypatch):
    _stub_visualization(monkeypatch, html="x" * 100)
    output = tmp_path / "nautilus"

    engine = _Engine()
    monkeypatch.setattr(engine, "generate_orders_report", lambda: pytest.fail("oversize HTML must stop export"))
    with pytest.raises(ValueError, match="per-artifact limit"):
        reports.export_backtest_reports(
            engine, output, venue="CFFEX", max_artifact_bytes=20,
            output_requests=frozenset({"backtest_report"}),
        )

    assert not output.exists()


def test_full_export_stops_when_compressed_csv_exceeds_limit(tmp_path, monkeypatch):
    import pandas as pd

    _stub_visualization(monkeypatch, html="<p>ok</p>")
    engine = _Engine()
    monkeypatch.setattr(engine, "generate_orders_report",
                        lambda: pd.DataFrame({"status": ["成交"] * 100}))
    monkeypatch.setattr(engine, "generate_positions_report", lambda: pytest.fail("do not export later reports"))
    output = tmp_path / "nautilus"
    with pytest.raises(ValueError, match=r"orders\.csv\.gz exceeds 64 bytes"):
        reports.export_backtest_reports(
            engine, output, venue="CFFEX", max_artifact_bytes=64,
            output_requests=frozenset({"backtest_orders", "backtest_fills", "backtest_positions"}),
        )
    assert not output.exists()
    assert list(tmp_path.iterdir()) == []


def test_full_export_compresses_large_csv_without_changing_rows(tmp_path, monkeypatch):
    import pandas as pd

    _stub_visualization(monkeypatch, html="<p>ok</p>")
    orders = pd.DataFrame({"status": ["成交"] * 2_000})
    engine = _Engine()
    monkeypatch.setattr(engine, "generate_orders_report", lambda: orders)
    output = tmp_path / "nautilus"

    receipt = reports.export_backtest_reports(
        engine, output, venue="CFFEX", max_artifact_bytes=8192,
        output_requests=frozenset({"backtest_orders", "backtest_fills"}),
    )

    compressed = output / "orders.csv.gz"
    assert not (output / "orders.csv").exists()
    with gzip.open(compressed, "rt", encoding="utf-8", newline="") as stream:
        assert stream.read() == orders.to_csv()
    assert next(item for item in receipt["artifacts"] if item["name"] == compressed.name) == {
        "name": compressed.name, "size_bytes": compressed.stat().st_size,
        "sha256": hashlib.sha256(compressed.read_bytes()).hexdigest(),
    }


def test_full_order_header_includes_fields_from_later_order_types():
    from io import StringIO
    from types import SimpleNamespace

    from server.services.nautilus_bridge.order_ledgers import write_order_ledgers

    class Order:
        def __init__(self, **row):
            self.row = row

        def to_dict(self):
            return dict(self.row)

        def events(self):
            return []

    data = {
        "market": Order(client_order_id="market", type="MARKET"),
        "stop": Order(client_order_id="stop", type="STOP_MARKET", trigger_price="117.2"),
    }
    engine = SimpleNamespace(cache=SimpleNamespace(
        client_order_ids=lambda: list(reversed(data)), order=data.get,
        orders_total_count=lambda: len(data),
    ))
    orders, fills = StringIO(), StringIO()
    write_order_ledgers(engine, orders, fills, batch_size=1)
    assert list(csv.DictReader(StringIO(orders.getvalue()))) == [
        {"client_order_id": "market", "type": "MARKET", "trigger_price": ""},
        {"client_order_id": "stop", "type": "STOP_MARKET", "trigger_price": "117.2"},
    ]


def test_orders_and_fills_alone_use_the_registered_artifact_contract(tmp_path, monkeypatch):
    _stub_visualization(monkeypatch)
    output = tmp_path / "execution"

    receipt = reports.export_backtest_reports(
        _Engine(), output, venue="CFFEX",
        output_requests=frozenset({"backtest_orders", "backtest_fills"}),
    )

    assert receipt["engine_version"] == NAUTILUS_VERSION
    assert receipt["output_requests"] == ["backtest_fills", "backtest_orders"]
    assert {item["name"] for item in receipt["artifacts"]} == {"orders.csv", "fills.csv"}
    assert {item.name for item in output.iterdir()} == {
        "orders.csv", "fills.csv", "nautilus_receipt.json",
    }
    assert json.loads((output / "nautilus_receipt.json").read_text()) == receipt


def test_account_scope_and_existing_destination_are_rejected(tmp_path, monkeypatch):
    _stub_visualization(monkeypatch)
    output = tmp_path / "nautilus"
    with pytest.raises(ValueError, match="venue is required"):
        reports.export_backtest_reports(
            _Engine(), output, venue=None,
            output_requests=frozenset({"backtest_account"}),
        )
    output.mkdir()
    with pytest.raises(FileExistsError):
        reports.export_backtest_reports(
            _Engine(), output, venue="CFFEX",
            output_requests=frozenset({"backtest_account"}),
        )


def test_capability_endpoint_requires_session_and_does_not_claim_live_support(monkeypatch):
    import server.modules.nautilus_workbench as workbench

    app = Flask(__name__)
    app.secret_key = "test-only"
    app.register_blueprint(nautilus_workbench_bp)
    client = app.test_client()
    assert client.get("/api/nautilus/capabilities").status_code == 401

    monkeypatch.setattr(workbench, "current_user", lambda: "test-user")
    result = client.get("/api/nautilus/capabilities")
    assert result.status_code == 200
    assert result.json["sandbox"]["available"] is False
    assert result.json["live"]["available"] is False
