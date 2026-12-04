"""Effective-dated commissions use NT's original FeeModel callback."""

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest

from server.services.nautilus_bridge.historical_fees import (
    FEE_FIELDS,
    FeeRuleAt,
    freeze_fee_schedule,
    freeze_fee_schedule_from_history,
)
from server.services.nautilus_bridge.trading_fields import (
    TradingFieldEvent,
    freeze_trading_field_timeline,
    iter_trading_field_timeline,
)
from tests.server.test_nautilus_bridge_historical_rule_events import (
    _bars,
    _engine,
    _instrument,
    _nt,
    _Probe,
)
from tests.server.test_nautilus_bridge_trading_fields import (
    SOURCE,
    _event,
    _provider,
    _rules,
)
from tests.nautilus_fee_reference import make_reference_fee_model, reference_commission
from tools.data.field_history import FieldHistoryProvider


def _rule(at: int, per_contract: str) -> FeeRuleAt:
    zero = Decimal(0)
    rate = (zero, Decimal(per_contract))
    return FeeRuleAt(at, Decimal(10000), (rate, rate, rate))


def test_fee_rule_uses_multiplier_for_notional_and_lot_component():
    rule = FeeRuleAt(
        1, Decimal(10000),
        ((Decimal("0.00001"), Decimal(2)),
         (Decimal(0), Decimal(3)),
         (Decimal(0), Decimal(5))),
    )
    assert reference_commission(rule, "open", Decimal(2), Decimal(100)) == Decimal(24)
    assert reference_commission(rule, "close_today", Decimal(2), Decimal(100)) == Decimal(10)
    with pytest.raises(ValueError, match="unknown fill action"):
        reference_commission(rule, "buy", Decimal(1), Decimal(100))  # type: ignore[arg-type]


def test_nautilus_fee_model_uses_actual_fill_clock_across_rule_boundary():
    _nt()
    instrument = _instrument()
    first_ns = _bars(instrument, count=1)[0].ts_event

    class ClockRef:
        def __init__(self):
            self.delegate = None

        def timestamp_ns(self):
            return self.delegate.timestamp_ns()

    clock = ClockRef()
    fee = make_reference_fee_model(
        (_rule(first_ns, "3"), _rule(first_ns + 60_000_000_000, "7")),
        clock=clock, currency="CNY",
    )
    engine = _engine(instrument, fee, latency_ns=30_000_000_000)
    probe = _Probe.make(instrument, buy_at=1)
    engine.add_strategy(probe)
    clock.delegate = probe.clock
    try:
        engine.add_data(_bars(instrument, count=4))
        engine.run()
        assert len(probe.fills) == 1
        assert str(probe.fills[0].commission) == "7.00 CNY"
    finally:
        engine.dispose()


def test_native_fees_follow_actual_fill_time_and_inventory_offset():
    _nt()
    from nautilus_trader._libnautilus import install_historical_fee_model
    from nautilus_trader.execution import MakerTakerFeeModel

    instrument = _instrument()
    bars = _bars(instrument, count=4)
    first_ns = bars[0].ts_event
    schedule = [
        (first_ns, "10000", [("0", "3"), ("0", "2"), ("0", "1")]),
        (first_ns + 60_000_000_000, "10000", [("0", "7"), ("0", "2"), ("0", "5")]),
    ]
    def configure_fee(engine, venue):
        install_historical_fee_model(engine, venue, {str(instrument.id): schedule})

    engine = _engine(
        instrument, MakerTakerFeeModel(Decimal(0), Decimal(0)),
        latency_ns=30_000_000_000, configure_fee=configure_fee,
    )
    probe = _Probe.make(instrument, buy_at=1, sell_at=3)
    engine.add_strategy(probe)
    try:
        engine.add_data(bars)
        engine.run()
        assert len(probe.fills) == 2
        assert probe.fills[0].ts_event >= schedule[1][0]
        assert [str(fill.commission) for fill in probe.fills] == ["7.00 CNY", "5.00 CNY"]
    finally:
        engine.dispose()


def test_nautilus_fee_model_rejects_missing_prior_rule():
    _nt()

    class Clock:
        def timestamp_ns(self):
            return 10

    fee = make_reference_fee_model(
        (_rule(11, "3"),), clock=Clock(), currency="CNY",
    )
    from nautilus_trader.model import Price, Quantity

    with pytest.raises(ValueError, match="no historical fee rule"):
        fee.get_commission(None, Quantity.from_str("1"), Price.from_str("100"), None)


def test_nautilus_fee_model_splits_fifo_close_by_trading_day_bucket():
    _nt()

    class Clock:
        def timestamp_ns(self):
            return 10

    zero = (Decimal(0), Decimal(0))
    schedule = (
        FeeRuleAt(
            1,
            Decimal(10000),
            (zero, (Decimal(0), Decimal(2)), (Decimal(0), Decimal(5))),
        ),
    )
    fee = make_reference_fee_model(schedule, clock=Clock(), currency="CNY")
    from nautilus_trader.model import Price, Quantity

    commission = fee.get_commission_with_position_context(
        None,
        Quantity.from_str("4"),
        Price.from_str("100"),
        None,
        None,
        Quantity.from_str("1"),
        Quantity.from_str("1"),
        Quantity.from_str("2"),
    )

    assert str(commission) == "9.00 CNY"


def test_fee_schedule_uses_exact_rule_change_boundary():
    timeline = freeze_trading_field_timeline(
        source=SOURCE, instrument="AU.SHFE",
        events=[_event(20, 59, date(2025, 1, 2)),
                _event(21, 0, date(2025, 1, 3))],
        provider=_provider(), rules=_rules(),
    )
    schedule = freeze_fee_schedule(timeline)
    assert len(schedule) == 2
    assert schedule[0].rates[2][1] == 1
    assert schedule[1].rates[2][1] == 4


def test_fee_schedule_rejects_a_delayed_sample_of_a_rule_change():
    timeline = freeze_trading_field_timeline(
        source=SOURCE, instrument="AU.SHFE",
        events=[_event(20, 59, date(2025, 1, 2)),
                _event(21, 1, date(2025, 1, 3))],
        provider=_provider(), rules=_rules(),
    )
    with pytest.raises(ValueError, match="outside an exact replay boundary"):
        freeze_fee_schedule(timeline)


def test_fee_schedule_rejects_out_of_order_unchanged_samples():
    timeline = freeze_trading_field_timeline(
        source=SOURCE, instrument="AU.SHFE",
        events=[_event(20, 58, date(2025, 1, 2)),
                _event(20, 59, date(2025, 1, 2))],
        provider=_provider(), rules=_rules(),
    )
    with pytest.raises(ValueError, match="strictly time ordered"):
        freeze_fee_schedule((timeline[1], timeline[0]))


def test_fee_schedule_consumes_stream_and_keeps_only_changes():
    timeline = iter_trading_field_timeline(
        source=SOURCE, instrument="AU.SHFE",
        events=[_event(20, 58, date(2025, 1, 2)),
                _event(20, 59, date(2025, 1, 2)),
                _event(21, 0, date(2025, 1, 3))],
        provider=_provider(), rules=_rules(),
    )
    assert len(freeze_fee_schedule(timeline)) == 2


def test_sparse_fee_freeze_inserts_exact_rule_event_between_bars():
    schedule = freeze_fee_schedule_from_history(
        source=SOURCE, instrument="AU.SHFE",
        events=[_event(20, 59, date(2025, 1, 2)),
                _event(21, 1, date(2025, 1, 3))],
        provider=_provider(),
    )
    assert len(schedule) == 2
    assert schedule[1].effective_ns == pd.Timestamp(
        "2025-01-02T21:00:00", tz="Asia/Shanghai",
    ).value


def test_fee_boundaries_include_exchange_defaults_only_for_the_instrument_exchange():
    provider = FieldHistoryProvider.from_records([
        {
            "provider": f"{exchange}:exchange-notice", "source_key": f"exchange/{exchange}/fee",
            "instrument": "*", "instrument_type": "future", "exchange": exchange,
            "scope_type": "exchange_default", "field_name": "CloseTodayRatioByVolume",
            "effective_trading_day": "2025-01-03", "effective_timestamp": timestamp, "value": 2,
        }
        for exchange, timestamp in (("SHFE", "2025-01-02 21:00"), ("DCE", "2025-01-02 22:00"))
    ])
    assert provider.effective_timestamps("AU2506.SHFE", ("CloseTodayRatioByVolume",)) == (
        pd.Timestamp("2025-01-02 21:00"),
    )


def test_sparse_fee_freeze_queries_boundaries_not_every_minute(monkeypatch):
    provider = _provider()
    resolve = provider.resolve_at
    lookups = 0

    def counted(*args, **kwargs):
        nonlocal lookups
        lookups += 1
        return resolve(*args, **kwargs)

    monkeypatch.setattr(provider, "resolve_at", counted)
    start = pd.Timestamp("2025-01-02 09:00:00")
    events = (
        TradingFieldEvent(start + pd.Timedelta(minutes=i), date(2025, 1, 2))
        for i in range(1000)
    )
    schedule = freeze_fee_schedule_from_history(
        source=SOURCE, instrument="AU.SHFE", events=events,
        provider=provider,
    )
    assert len(schedule) == 2
    assert lookups == 3 * (1 + len(FEE_FIELDS))


def test_physical_fee_freeze_skips_days_with_invariant_rules(monkeypatch):
    provider = _provider()
    resolve = provider.resolve_at
    lookups = []

    def counted(*args, **kwargs):
        lookups.append(args[2])
        return resolve(*args, **kwargs)

    monkeypatch.setattr(provider, "resolve_at", counted)
    events = [
        TradingFieldEvent(day + pd.Timedelta(hours=9), day.date())
        for day in pd.date_range("2025-01-02", periods=250)
    ]

    class TimestampOnly:
        effective_timestamps = provider.effective_timestamps
        resolve_at = resolve

    schedule = freeze_fee_schedule_from_history(
        source=SOURCE, instrument="AU2506.SHFE", events=events, provider=provider,
    )
    baseline = freeze_fee_schedule_from_history(
        source=SOURCE, instrument="AU2506.SHFE", events=events, provider=TimestampOnly(),
    )
    assert schedule == baseline
    assert len(schedule) == 2
    assert len(lookups) == 3 * (1 + len(FEE_FIELDS))


def test_fee_freeze_requires_only_multiplier_and_commission_history():
    events = [_event(20, 59, date(2025, 1, 2)), _event(21, 1, date(2025, 1, 3))]
    schedule = freeze_fee_schedule_from_history(
        source=SOURCE, instrument="AU.SHFE", events=events,
        provider=_provider(missing="LongMarginRatioByMoney"),
    )
    assert [rule.rates[2][1] for rule in schedule] == [1, 4]
    with pytest.raises(ValueError, match="missing OpenRatioByMoney"):
        freeze_fee_schedule_from_history(
            source=SOURCE, instrument="AU.SHFE", events=events,
            provider=_provider(missing="OpenRatioByMoney"),
        )


@pytest.mark.parametrize("instrument", ["AU.SHFE", "AU2506.SHFE"])
def test_sparse_fee_freeze_rejects_day_only_change_without_session_boundary(instrument):
    frame = _provider().frame
    rows = frame.drop(columns=[name for name in frame if name.startswith("_")]).to_dict("records")
    rows.append({
        "provider": "SHFE:exchange-notice", "source_key": "exchange/au/day-only-fee",
        "instrument": "AU", "instrument_type": "future",
        "field_name": "CloseTodayRatioByVolume",
        "effective_trading_day": "2025-01-04", "value": 5,
    })
    events = (
        TradingFieldEvent(pd.Timestamp(at), day)
        for at, day in (("2025-01-03 09:00", date(2025, 1, 3)),
                        ("2025-01-04 09:00", date(2025, 1, 4)))
    )
    with pytest.raises(ValueError, match="outside an exact replay boundary"):
        freeze_fee_schedule_from_history(
            source=SOURCE, instrument=instrument, events=events,
            provider=FieldHistoryProvider.from_records(rows),
        )


def test_catalog_fee_schedule_uses_observed_trading_day_and_source_member():
    from server.services.nautilus_bridge.catalog_fees import freeze_catalog_fee_schedule
    from server.services.nautilus_bridge.trading_fields import HistoricalTradingFieldBinding

    before = pd.Timestamp("2025-01-02 20:59", tz="Asia/Shanghai").value
    after = pd.Timestamp("2025-01-02 21:01", tz="Asia/Shanghai").value
    binding = HistoricalTradingFieldBinding(
        SOURCE, "test:exchange", "effective_timestamp_or_trading_day", _provider(),
    )
    receipt = {
        "member_id": SOURCE.member_key, "instrument_id": "AU2506.SHFE", "contract_uid": "SHFE|F|AU|2506",
        "first_event_ns": before, "last_event_ns": after, "selected_count": 2,
        "session_summaries": [
            {"trading_day": "2025-01-02", "start_ns": before - 60_000_000_000, "end_ns": before, "bar_count": 1},
            {"trading_day": "2025-01-03", "start_ns": after - 60_000_000_000, "end_ns": after, "bar_count": 1},
        ],
    }
    schedule = freeze_catalog_fee_schedule(binding=binding, receipt=receipt)
    assert [rule.rates[2][1] for rule in schedule] == [1, 4]
    assert schedule[1].effective_ns == after - 60_000_000_000
    with pytest.raises(ValueError, match="same market member"):
        freeze_catalog_fee_schedule(binding=binding, receipt={**receipt, "member_id": "different"})
    with pytest.raises(ValueError, match="selected bars"):
        freeze_catalog_fee_schedule(binding=binding, receipt={**receipt, "selected_count": 3})


@pytest.mark.parametrize("transport", ["catalog", "shared"])
def test_historical_fee_replay_classifies_a_real_next_day_close(request, transport):
    from contextlib import ExitStack
    from pathlib import Path
    from tempfile import TemporaryDirectory

    _nt()
    from nautilus_trader._libnautilus import install_historical_fee_model
    from nautilus_trader.execution import MakerTakerFeeModel
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input, replay_catalog_batches
    from server.services.nautilus_bridge.replay.inventory_roll import stage_inventory_rolls
    from tests.benchmarks.bench_nautilus_real_t_tl_policy_matrix import _isolated_shared_cache, _local_data_io
    from tests.nautilus_catalog_fixture import stage_real_contract_catalog

    scratch = TemporaryDirectory(prefix="tr-fee-roll-", dir="/tmp")
    request.addfinalizer(scratch.cleanup)
    tmp_path = Path(scratch.name)
    root = tmp_path / "catalogs"
    root.mkdir()
    item = stage_real_contract_catalog(root, count=330, batch_bars=256)
    opened = _load_input(item)
    _, _, receipt, instrument = opened
    identity = str(instrument.id)
    closes = stage_inventory_rolls(
        [opened], instrument_ids={identity}, settled_ids=frozenset(), root=root / "rolls",
    )
    assert len(closes) == 1 and closes[0]["count"] == 1
    assert closes[0]["first_available_ns"] == receipt["session_summaries"][0]["end_ns"] + 1

    def configure_fee(engine, venue):
        schedule = [(
            receipt["session_summaries"][0]["start_ns"], "10000",
            [("0", "3"), ("0", "7"), ("0", "19")],
        )]
        install_historical_fee_model(engine, venue, {identity: schedule})

    engine = _engine(instrument, MakerTakerFeeModel(Decimal(0), Decimal(0)), configure_fee=configure_fee)
    probe = _Probe.make(instrument, buy_at=1, sell_at=receipt["session_summaries"][0]["bar_count"] + 1)
    try:
        engine.add_strategy(probe)
        with ExitStack() as stack:
            if transport == "shared":
                stack.enter_context(_isolated_shared_cache(tmp_path))
                stack.enter_context(_local_data_io(tmp_path))
            result = replay_catalog_batches(
                engine, [opened], max_input_bars=330, additional_catalogs=closes,
                input_transport=transport,
            )
        assert result["input_transport"] == transport
        assert result["bars"] == 330
        assert result["settlements"] == 0
        assert result["additional_events"] == 1
        assert [str(fill.commission) for fill in probe.fills] == ["3.00 CNY", "7.00 CNY"]
    finally:
        engine.dispose()


@pytest.mark.parametrize("field,message", [
    ("source_node_id", "differs from the selected installation"),
    ("source_manager_id", "differs from the selected installation"),
    ("bundle_id", "differs from the selected installation"),
    ("bundle_version", "differs from the selected installation"),
    ("bundle_fingerprint", "differs from the selected installation"),
    ("source_installation_ref", "outside the selected source installations"),
    ("member_id", "outside the selected source installations"),
])
def test_bound_fee_reads_share_one_provider_and_reject_other_source(monkeypatch, field, message):
    from types import SimpleNamespace
    from dataclasses import asdict
    from traderesearch_data.execution import BundleInstallation
    from server.services.nautilus_bridge import catalog_fees, source_registry
    from server.services.nautilus_bridge.trading_fields import HistoricalTradingFieldBinding

    installation = BundleInstallation("manager", "node-a", "local", "Local", "1", "sha256:" + "1" * 64, "owner")
    calls = []

    def resolve(member, **kwargs):
        calls.append((member, kwargs))
        return HistoricalTradingFieldBinding(
            SOURCE, "test:exchange", "effective_timestamp_or_trading_day", _provider(),
        )

    monkeypatch.setattr(source_registry, "from_server_sources", lambda: SimpleNamespace(resolve_installed_member=resolve))
    monkeypatch.setattr(catalog_fees, "bind_trading_fields_from_catalog", lambda bound: bound)
    start = pd.Timestamp("2025-01-02 09:00", tz="Asia/Shanghai").value
    end = start + 60_000_000_000
    first = {
        "member_id": SOURCE.member_key, "bundle_id": installation.bundle_id,
        "bundle_version": installation.bundle_version, "bundle_fingerprint": installation.bundle_fingerprint,
        "source_installation_ref": installation.installation_ref,
        "source_manager_id": installation.authority, "source_node_id": installation.node_id,
        "instrument_id": "AU2506.SHFE", "contract_uid": "SHFE|F|AU|2506",
        "first_event_ns": end, "last_event_ns": end, "selected_count": 1,
        "session_summaries": [{
            "trading_day": "2025-01-02", "start_ns": start, "end_ns": end, "bar_count": 1,
        }],
    }
    second = {**first, "instrument_id": "AU2508.SHFE", "contract_uid": "SHFE|F|AU|2508"}
    binding = {"target": {"manager_id": "manager", "node_id": "node-a"}, "inputs": [{
        "offer": {"installation": asdict(installation), "member_id": SOURCE.member_key},
        "runtime_adapter": {"member_key": SOURCE.member_key, "adapter_id": SOURCE.adapter_id, "frequency": "MIN1"},
        "source_ref": installation.source_ref(SOURCE.member_key),
    }]}
    assert set(catalog_fees.freeze_fees_from_bound_catalogs([first, second], binding=binding)) == {
        "AU2506.SHFE", "AU2508.SHFE",
    }
    assert calls == [(SOURCE.member_key, {"installation": installation, "adapter_id": SOURCE.adapter_id, "frequency": "MIN1"})]
    calls.clear()
    with pytest.raises(ValueError, match=message):
        catalog_fees.freeze_fees_from_bound_catalogs([{**first, field: "different"}], binding=binding)
    assert not calls
