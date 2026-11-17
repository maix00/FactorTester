"""Isolated real T/TL catalog replay; never creates a production Job."""

from __future__ import annotations

from decimal import Decimal
from itertools import islice
from pathlib import Path

import pytest

from server.services.nautilus_bridge.replay.catalog_replay import (
    ReplayInput,
    preflight_catalogs,
    run_small_catalog_replay,
)
from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog
from server.services.nautilus_bridge.market_data import (
    FuturesContractSpec,
    iter_minute_bars,
)
from tests.nautilus_runtime import require_nautilus
from tests.nautilus_source_fixture import resolved_contract_minute_source

ROOT = Path("/Users/maxdeux/Documents/GTHT/data/sources/LocalCNFutures")


def _real_catalog(tmp_path, code="T", month="2403", count=8, *, batch_bars=3, **source_identity):
    source = ROOT / f"data_mink_product/CFFEX_F_{code}_{month}.parquet"
    if not source.is_file():
        pytest.skip("read-only local T/TL source unavailable")
    original = list(islice(iter_minute_bars(source, batch_size=max(4, batch_bars)), count))
    assert len(original) == count
    prices = (
        value
        for bar in original
        for value in (bar.open, bar.high, bar.low, bar.close)
    )
    price_precision = max(
        max(0, -value.normalize().as_tuple().exponent)
        for value in prices
    )
    spec = FuturesContractSpec(
        instrument_code=f"{code}{month}", venue="CFFEX", underlying=code,
        # This synthetic execution probe only needs a valid Decimal grid for
        # the source bars. Its metadata is not exchange tick-size authority.
        price_increment=Decimal(1).scaleb(-price_precision),
        price_precision=price_precision,
        multiplier=Decimal("10000"), currency="CNY",
        activation_ns=1, expiration_ns=2_000_000_000_000_000_000,
        margin_init=Decimal("0.02"), margin_maint=Decimal("0.02"),
        provenance="synthetic replay probe metadata, not exchange authority",
        resolved_source=resolved_contract_minute_source(),
    )
    catalog = tmp_path / "catalog"
    receipt = stage_contract_minute_catalog(
        source, catalog, contract_uid=f"CFFEX|F|{code}|{month}",
        instrument_spec=spec,
        start_ns=original[0].clock.interval_end_ns,
        end_ns=original[-1].clock.interval_end_ns,
        batch_bars=batch_bars, max_bars=count, **source_identity,
    )
    return ReplayInput(catalog, receipt.contract_uid)


@pytest.mark.parametrize("changed_field", [
    "source_sha256", "bundle_version", "bundle_fingerprint", "source_node_id",
])
def test_reopened_physical_catalog_matches_typed_source_identity(tmp_path, changed_field):
    import json
    from dataclasses import replace

    from server.services.nautilus_bridge.replay.catalog_replay import _load_input
    from traderesearch_data.nautilus import CatalogMemberRef

    require_nautilus()
    identity = {
        "bundle_id": "fixture-bundle", "member_id": "fixture-minute",
        "bundle_version": "1", "bundle_fingerprint": "sha256:" + "a" * 64,
        "source_manager_id": "manager-a", "source_node_id": "node-a",
        "source_installation_ref": "fixture-installation",
    }
    physical = _real_catalog(tmp_path, **identity)
    receipt_path = physical.catalog_dir / "factor_tester_catalog_receipt.json"
    receipt = json.loads(receipt_path.read_text())
    assert {name: receipt[name] for name in identity} == identity
    ref = CatalogMemberRef(
        authority="fixture-installation", product_ref="fixture/T", source_product_ref="T",
        contract_uid=physical.expected_contract_uid, catalog_dir=physical.catalog_dir,
        bar_type=receipt["bar_type"], source_revision=receipt["source_sha256"],
        **identity,
    )
    bound = replace(physical, frozen_ref=ref)
    assert str(_load_input(bound)[3].id) == "T2403.CFFEX"
    receipt[changed_field] = "different"
    receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match=f"{changed_field} differs"):
        _load_input(bound)


@pytest.mark.parametrize(("change", "message"), [
    ("unlisted", "inventory differs"),
    ("duplicate", "duplicate Parquet path"),
    ("missing", "inventory differs"),
    ("symlink", "contains a symbolic link"),
])
def test_replay_rejects_a_catalog_outside_its_frozen_file_inventory(tmp_path, change, message):
    import json
    import shutil

    from server.services.nautilus_bridge.replay.catalog_replay import _load_input

    require_nautilus()
    physical = _real_catalog(tmp_path)
    receipt_path = physical.catalog_dir / "factor_tester_catalog_receipt.json"
    receipt = json.loads(receipt_path.read_text())
    first = receipt["catalog_files"][0]
    source = physical.catalog_dir / first["path"]
    if change == "unlisted":
        shutil.copyfile(source, source.with_name("unlisted.parquet"))
    elif change == "duplicate":
        receipt["catalog_files"].append(first)
        receipt_path.write_text(json.dumps(receipt))
    elif change == "symlink":
        target = tmp_path / "outside.parquet"
        source.rename(target)
        source.symlink_to(target)
    else:
        source.rename(source.with_suffix(".unused"))
    with pytest.raises(ValueError, match=message):
        _load_input(physical)


@pytest.mark.parametrize("code,month", [("T", "2403"), ("TL", "2406")])
def test_real_small_window_market_replay_and_native_reports(tmp_path, code, month):
    require_nautilus()
    pytest.importorskip("pyarrow")
    item = _real_catalog(tmp_path, code, month)
    out = tmp_path / "reports"
    result = run_small_catalog_replay(
        (item,), out, max_input_bars=8, batch_minutes=3,
        report_outputs=frozenset({"backtest_report", "backtest_account"}),
    )
    assert result.input_bars == 8
    assert result.batch_count >= 2
    assert result.max_batch_bars <= 3
    assert result.native_iterations == 8
    assert result.native_orders == 0
    assert result.factor_claim.startswith("none")
    assert (out / "tearsheet.html").stat().st_size > 100
    assert (out / "account.csv").is_file()
    assert {path.name for path in out.iterdir()} == {
        "tearsheet.html", "account.csv", "nautilus_receipt.json", "replay_receipt.json",
    }


def test_real_t_catalog_reports_native_returns_on_both_sides_of_sample_split(
    tmp_path, monkeypatch,
):
    require_nautilus()
    import pandas as pd
    from nautilus_trader.analysis import MaxDrawdown
    from nautilus_trader.analysis.tearsheet import _resolve_tearsheet_returns
    from server.services.nautilus_bridge.replay import catalog_replay
    from server.services.nautilus_bridge.reports import export_backtest_reports

    item = _real_catalog(tmp_path, count=720, batch_bars=256)
    split_date = "2024-01-03"
    cutoff = pd.Timestamp("2024-01-04", tz="UTC")
    observations = {}

    def export(engine, output, *, venue, output_requests):
        daily = _resolve_tearsheet_returns(engine)
        observations.update({
            "in_sample": daily.loc[daily.index < cutoff],
            "out_of_sample": daily.loc[daily.index >= cutoff],
        })
        return export_backtest_reports(
            engine, output, venue=venue, output_requests=output_requests,
            evaluation_split_date=split_date,
            performance_window={
                "performance_eligible": True, "settings": {"mode": "auto"},
                "performance_start_ns": pd.Timestamp("2024-01-02", tz="UTC").value,
                "performance_end_ns": pd.Timestamp("2024-01-04T23:59Z").value,
            },
        )

    monkeypatch.setattr(catalog_replay, "export_backtest_reports", export)
    output = tmp_path / "split-reports"
    replay = run_small_catalog_replay(
        (item,), output, max_input_bars=720, max_replay_days=3,
        batch_minutes=64, synthetic_order_probe=True,
        report_outputs=frozenset({"backtest_report", "backtest_fills"}),
    )

    assert replay.native_iterations == 720
    receipt = replay.reports
    assert receipt["evaluation_split_date"] == split_date
    for name, series in observations.items():
        assert len(series) > 0
        section = receipt["return_segments"][name]
        assert section["observations"] == len(series)
        statistic = MaxDrawdown()
        expected = statistic.calculate_from_returns({stamp.value: value for stamp, value in series.items()})
        assert section["statistics"][statistic.name] == expected
    assert receipt["return_segments"]["full"]["observations"] == sum(map(len, observations.values()))
    assert (output / "fills.csv").stat().st_size > 0


def test_real_t_turnover_counts_native_fills_and_uses_opening_equity(tmp_path):
    import csv

    require_nautilus()
    item = _real_catalog(tmp_path)
    destination = tmp_path / "turnover-reports"
    replay = run_small_catalog_replay(
        (item,), destination, max_input_bars=8, synthetic_order_probe=True,
        report_outputs=frozenset({"backtest_fills", "backtest_turnover"}),
    )
    with (destination / "fills.csv").open(newline="") as stream:
        fills = list(csv.DictReader(stream))
    with (destination / "turnover.csv").open(newline="") as stream:
        day, = csv.DictReader(stream)
    traded = sum(Decimal(fill["last_qty"]) * Decimal(fill["last_px"]) * 10_000 for fill in fills)

    assert int(day["fills"]) == len(fills) > 0
    assert day["utc_date"] == "2024-01-02"
    assert day["currency"] == "CNY"
    assert Decimal(day["opening_equity"]) == 1_000_000
    assert Decimal(day["executed_notional"]) == traded
    assert float(day["turnover"]) == pytest.approx(float(traded / 1_000_000))
    assert not day["unavailable_reason"]
    assert replay.reports["turnover"]["accounts"] == [{
        "account_id": day["account_id"], "fill_days": 1,
        "observations": 1, "average": float(day["turnover"]),
    }]


def test_synthetic_order_probe_is_labeled_and_never_claims_factor_result(tmp_path, monkeypatch):
    import csv
    from io import StringIO

    from server.services.nautilus_bridge import reports
    from server.services.nautilus_bridge.account_ledger import write_account_ledger
    from server.services.nautilus_bridge.order_ledgers import write_order_ledgers
    from server.services.nautilus_bridge.position_ledger import write_position_ledger

    require_nautilus()
    pytest.importorskip("pyarrow")

    def verify_ledgers(engine, order_sink, fill_sink, *, events=None):
        assert events is None
        orders, fills = StringIO(), StringIO()
        write_order_ledgers(engine, orders, fills, batch_size=1)
        assert orders.getvalue() == engine.generate_orders_report().to_csv()
        assert fills.getvalue() == engine.generate_fills_report().to_csv()
        order_sink.write(orders.getvalue())
        fill_sink.write(fills.getvalue())

    def verify_account(engine, venue, sink):
        account = StringIO()
        write_account_ledger(engine, venue, account)
        expected = StringIO(engine.generate_account_report(venue=venue).to_csv())
        actual = StringIO(account.getvalue())
        assert next(csv.reader(actual)) == next(csv.reader(expected))
        assert sorted(csv.reader(actual)) == sorted(csv.reader(expected))
        sink.write(account.getvalue())

    def verify_positions(engine, sink):
        positions = engine.cache.positions()
        assert positions
        # Exercise archived rows on both sides of the batch boundary.
        # Nautilus assigns them IDs distinct from the current position.
        for _ in range(520):
            engine.cache.snapshot_position(positions[0])

        from nautilus_trader.analysis import PortfolioStatistic
        from nautilus_trader.model import OrderFilled, Position

        fill = positions[0].events()[0].to_dict()
        fill["position_id"] = "P-ARCHIVE-ONLY"
        fill["ts_event"] += 7
        instrument = engine.cache.instrument(positions[0].instrument_id)
        archived = Position(instrument, OrderFilled.from_dict(fill))
        engine.cache.snapshot_position(archived)
        assert engine.cache.position(archived.id) is None

        class PositionsObserved(PortfolioStatistic):
            def calculate_from_positions(self, analyzed):
                self.events_by_position = {
                    str(position.id): len(position.events()) for position in analyzed
                }
                return float(len(analyzed))

        observation = PositionsObserved()
        engine.portfolio.register_statistic(observation)
        stats = engine.portfolio.statistics()
        assert stats.general["Positions Observed"] == len(positions) + 520
        for position in positions:
            assert observation.events_by_position[str(position.id)] == len(position.events())

        expected = engine.generate_positions_report().to_csv()
        result = StringIO()
        write_position_ledger(engine, result)
        assert result.getvalue() == expected
        sink.write(result.getvalue())

    monkeypatch.setattr(reports, "write_order_ledgers", verify_ledgers)
    monkeypatch.setattr(reports, "write_account_ledger", verify_account)
    monkeypatch.setattr(reports, "write_position_ledger", verify_positions)
    item = _real_catalog(tmp_path)
    result = run_small_catalog_replay(
        (item,), tmp_path / "reports", max_input_bars=8,
        batch_minutes=3, synthetic_order_probe=True,
        report_outputs=frozenset({
            "backtest_orders", "backtest_fills", "backtest_account", "backtest_positions",
        }),
    )
    assert result.mode == "synthetic_order_probe"
    assert result.native_orders >= 1
    assert result.factor_claim.startswith("none")
    assert result.next_bar_open_orders == 2
    assert result.max_batch_events == result.max_batch_bars
    assert len(result.probe_fill_prices) == result.native_orders
    assert "native open leg" in result.execution_assumptions[1]
    assert "liquidity_consumption" in result.execution_assumptions[2]
    assert "not a configurable whole-Bar participation-rate cap" in result.execution_assumptions[4]


def test_t_and_tl_share_one_native_replay_clock_without_second_panel(tmp_path):
    require_nautilus()
    pytest.importorskip("pyarrow")
    (tmp_path / "t").mkdir()
    (tmp_path / "tl").mkdir()
    t = _real_catalog(tmp_path / "t", "T", "2403")
    tl = _real_catalog(tmp_path / "tl", "TL", "2406")
    result = run_small_catalog_replay(
        (t, tl), tmp_path / "reports", max_input_bars=16, batch_minutes=3,
        position_cost_basis="WEIGHTED_AVERAGE",
        position_cost_basis_by_instrument={
            "T2403.CFFEX": "FIFO",
            "TL2406.CFFEX": "HIFO",
        })
    assert result.input_bars == result.native_iterations == 16
    assert len(result.instrument_ids) == 2
    assert result.max_batch_bars <= 6
    assert result.native_orders == 0
    assert result.reports == {}
    assert {path.name for path in (tmp_path / "reports").iterdir()} == {"replay_receipt.json"}
    assert result.position_cost_basis == "WEIGHTED_AVERAGE"
    assert result.position_cost_basis_by_instrument == {
        "T2403.CFFEX": "FIFO", "TL2406.CFFEX": "HIFO",
    }


def test_frozen_ref_without_resolved_expression_is_not_misrepresented(tmp_path):
    with pytest.raises(NotImplementedError, match="ref alone"):
        run_small_catalog_replay(
            (ReplayInput(tmp_path / "missing", "CFFEX|F|T|2403"),),
            tmp_path / "out", frozen_factor_ref="factor:v2:example")


@pytest.mark.parametrize(("invalid_fields", "error"), [
    ({"selected_count": True}, "frozen row count"),
    ({"selected_count": 2.75}, "frozen row count"),
    ({"selected_count": "2"}, "frozen row count"),
    ({"first_available_ns": 50, "last_available_ns": 40}, "invalid replay range"),
    ({"last_available_ns": 50.5}, "invalid replay range"),
    ({"selected_count": 4}, "explicit replay bar cap"),
])
def test_preflight_checks_each_receipt_before_aggregating(invalid_fields, error):
    receipt = {"selected_count": 2, "first_available_ns": 10, "last_available_ns": 100}
    opened = [
        (None, None, receipt, None),
        (None, None, {**receipt, **invalid_fields}, None),
    ]
    with pytest.raises(ValueError, match=error):
        preflight_catalogs(iter(opened), max_input_bars=5)


def test_native_catalog_batch_binding_matches_frozen_range_and_can_close_early(tmp_path):
    require_nautilus()
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input
    _, catalog, receipt, _ = _load_input(_real_catalog(tmp_path))
    args = dict(identifiers=[receipt["bar_type"]], start=receipt["first_available_ns"],
                end=receipt["last_available_ns"])
    expected = catalog.query_bars(**args)
    session = catalog.query_bar_batches(**args, chunk_size=2, max_timestamp_group_rows=2,
                                         memory_limit_bytes=32 * 1024 * 1024)
    actual = []
    sizes = []
    while (batch := session.next_batch()) is not None:
        sizes.append(len(batch))
        actual.extend(batch)
    assert sizes == [2,2,2,2]
    assert actual == expected
    assert session.next_batch() is None
    session.close()
    early = catalog.query_bar_batches(**args, chunk_size=2)
    assert len(early.next_batch()) == 2
    early.close()
    assert early.next_batch() is None
