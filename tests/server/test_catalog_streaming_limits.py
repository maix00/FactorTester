"""Limits must be checked before Bar queries; native replay batches are bounded."""
from types import SimpleNamespace

import pytest

from server.services.nautilus_bridge.replay.catalog_replay import (
    MINUTE_NS, replay_catalog_batches,
)


class Catalog:
    def __init__(self, count=8, delay=100):
        self.bars = [SimpleNamespace(ts_init=index * MINUTE_NS + delay) for index in range(count)]
        self.queries = []
        self.sessions = []

    def query_bar_batches(self, **kwargs):
        raise AssertionError("native replay must not materialize Python batches")


def opened(catalog):
    return (None, catalog, {"bar_type": "A-1-MINUTE-LAST-EXTERNAL", "selected_count": len(catalog.bars),
                            "first_available_ns": catalog.bars[0].ts_init,
                            "last_available_ns": catalog.bars[-1].ts_init}, None)


def test_oversized_receipt_fails_before_querying_any_bars():
    catalog = Catalog()
    with pytest.raises(ValueError, match="bar cap"):
        replay_catalog_batches(SimpleNamespace(), [opened(catalog)], max_input_bars=7)
    assert catalog.queries == []


def test_native_replay_receives_frozen_bounds_without_python_queries():
    catalog = Catalog(delay=MINUTE_NS * 2)
    calls = []
    def run_catalogs(**kwargs):
        calls.append(kwargs)
        return (8, 3, 3, [8])
    engine = SimpleNamespace(run_catalogs=run_catalogs, iteration=8)
    result = replay_catalog_batches(engine, [opened(catalog)], max_input_bars=8, batch_minutes=3)
    assert (result["bars"], result["batch_count"], result["max_batch_bars"]) == (8, 3, 3)
    assert result["settlements"] == 0
    assert result["process_peak_rss_bytes"] > 0
    assert len(result["source_inputs"]) == 1
    assert len(calls) == 1
    # Nautilus treats the bounds as strict event-time cutoffs, so widen by one
    # nanosecond to preserve both endpoints of the frozen inclusive interval.
    assert calls[0]["start"] == catalog.bars[0].ts_init - 1
    assert calls[0]["end"] == catalog.bars[-1].ts_init + 1
    assert calls[0]["chunk_size"] == 3
    assert calls[0]["max_chunk_events"] == 250_000
    assert all(config.optimize_file_loading for config in calls[0]["data"])
    assert catalog.queries == []


def test_native_failure_is_not_retried_through_python_merge():
    catalog = Catalog()
    def fail(**kwargs):
        raise RuntimeError("native failed")
    engine = SimpleNamespace(run_catalogs=fail)
    with pytest.raises(RuntimeError, match="native failed"):
        replay_catalog_batches(engine, [opened(catalog)], max_input_bars=8)
    assert catalog.queries == []


@pytest.mark.parametrize("transport", ["catalog", "shared"])
@pytest.mark.parametrize("enable_settlement", [False, True])
def test_replay_budget_counts_only_enabled_native_streams(monkeypatch, transport, enable_settlement):
    from nautilus_trader import _libnautilus

    catalog = Catalog()
    folder, _, receipt, _ = opened(catalog)
    receipt["contract_uid"] = "TEST|F|A|2403"
    receipt["settlement_input"] = {"source_sha256": "a" * 64, "rule_set_ref": "fixture:rules"}
    receipt["settlement_records"] = [{
        "contract_uid": "TEST|F|A|2403", "trading_day": "2024-01-02",
        "settlement_price": "103", "event_ns": catalog.bars[2].ts_init,
    }]
    instrument = SimpleNamespace(id="A.TEST")
    settle_count = int(enable_settlement)
    expected_counts = [8, 1] if enable_settlement else [8]
    from server.services.nautilus_bridge.replay import settlement

    verified = []

    def verify_native_closes(folder_arg, catalog_arg, receipt_arg, records):
        assert (folder_arg, catalog_arg, receipt_arg) == (folder, catalog, receipt)
        assert records == tuple(receipt["settlement_records"])
        verified.append(records)

    monkeypatch.setattr(settlement, "verify_catalog_settlement_events", verify_native_closes)

    def assert_streams(streams, budget):
        assert len(streams) == len(expected_counts)
        assert budget == 1024 // len(expected_counts)
        return (8 + settle_count, 1, 8 + settle_count, expected_counts)

    def native_catalog(**options):
        return assert_streams(options["data"], options["query_memory_limit_bytes"])

    def native_shared(engine, sources, **options):
        return assert_streams(sources, options["max_input_batch_bytes"])

    monkeypatch.setattr(_libnautilus, "replay_shared_inputs", native_shared)
    engine = SimpleNamespace(iteration=8 + settle_count, run_catalogs=native_catalog)
    result = replay_catalog_batches(
        engine, [(folder, catalog, receipt, instrument)], max_input_bars=8,
        query_memory_limit_bytes=1024, input_transport=transport,
        daily_settlement_instrument_ids=("A.TEST",) if enable_settlement else (),
    )
    assert result["bars"] == 8
    assert result["settlements"] == settle_count
    assert len(verified) == settle_count


def test_enabled_instrument_requires_a_frozen_settlement_stream():
    catalog = Catalog()
    folder, _, receipt, _ = opened(catalog)
    with pytest.raises(ValueError, match="A.TEST"):
        replay_catalog_batches(
            SimpleNamespace(), [(folder, catalog, receipt, SimpleNamespace(id="A.TEST"))],
            max_input_bars=8, daily_settlement_instrument_ids=("A.TEST",),
        )


def test_partial_native_shutdown_does_not_publish_a_complete_receipt():
    catalog = Catalog()
    engine = SimpleNamespace(run_catalogs=lambda **_: (4, 1, 4, [8]),
                             get_result=lambda: SimpleNamespace(iterations=4))
    with pytest.raises(ValueError, match="count differs"):
        replay_catalog_batches(engine, [opened(catalog)], max_input_bars=8)


@pytest.mark.parametrize("cap", [1, 4])
def test_native_two_product_timestamp_group_and_hard_cap(tmp_path, cap):
    from tests.nautilus_runtime import require_nautilus
    from tests.nautilus_catalog_fixture import stage_real_contract_catalog
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input
    require_nautilus()
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import AccountType, Currency, Money, OmsType, Venue
    from decimal import Decimal
    rows = []
    for code, month in (("T", "2403"), ("TL", "2406")):
        folder = tmp_path / code
        folder.mkdir()
        rows.append(_load_input(stage_real_contract_catalog(folder, code=code, month=month, count=8)))
    engine = BacktestEngine(config=BacktestEngineConfig(bypass_logging=True, run_analysis=False))
    try:
        engine.add_venue(venue=Venue("CFFEX"), oms_type=OmsType.NETTING,
                         account_type=AccountType.MARGIN, base_currency=Currency.from_str("CNY"),
                         starting_balances=[Money.from_str("1000000 CNY")],
                         fee_model=MakerTakerFeeModel(maker_rate=Decimal(0), taker_rate=Decimal(0)))
        for row in rows:
            engine.add_instrument(row[3])
        if cap == 1:
            with pytest.raises(RuntimeError, match="hard event cap"):
                replay_catalog_batches(engine, rows, max_input_bars=16,
                                       batch_minutes=1, max_batch_bars=cap)
            assert engine.get_result().iterations == 0
        else:
            result = replay_catalog_batches(engine, rows, max_input_bars=16,
                                             batch_minutes=1, max_batch_bars=cap)
            assert (result["bars"], result["batch_count"], result["max_batch_bars"]) == (16, 8, 2)
            assert result["settlements"] == 0
            assert len(result["source_inputs"]) == 2
            assert engine.get_result().iterations == 16
    finally:
        engine.dispose()


def test_per_source_mismatch_cannot_cancel_out_in_total_count():
    first, second = Catalog(count=8), Catalog(count=8)
    engine = SimpleNamespace(run_catalogs=lambda **_: (16, 4, 4, [7, 9]),
                             get_result=lambda: SimpleNamespace(iterations=16))
    with pytest.raises(ValueError, match="per-source"):
        replay_catalog_batches(engine, [opened(first), opened(second)], max_input_bars=16)
