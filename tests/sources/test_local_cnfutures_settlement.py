from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import pytest

from sources.LocalCNFutures.settlement import read_settlement_input
from sources.LocalCNFutures.settlement_rules import active_rule_ref, read_rule_snapshot
from tests.nautilus_catalog_fixture import real_settlement_catalog_input
from traderesearch_data.nautilus import CatalogSettlementPin


def write_rule_snapshot(tmp_path, monkeypatch, calendars, *, version=1):
    monkeypatch.setenv("GTHT_ARTIFACT_DIR_LOCALCNFUTURES", str(tmp_path))
    root = tmp_path / "settlement_rules"
    root.mkdir(exist_ok=True)
    raw = json.dumps({"version": version, "products": calendars}, sort_keys=True).encode()
    digest = sha256(raw).hexdigest()
    snapshot = root / f"{digest}.json"
    snapshot.write_bytes(raw)
    reference = f"settlement-rules:sha256:{digest}"
    (root / "active").write_text(reference)
    return reference, snapshot


def treasury_calendars(days):
    from datetime import datetime, time
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Asia/Shanghai")
    return {
        product: {
            "first_day": days[0].isoformat(), "last_day": days[-1].isoformat(),
            "timezone": str(zone), "authority": "exchange_calendar",
            "source_key": "acceptance calendar fixture",
            "sessions": [{
                "day": day.isoformat(), "eligible": True,
                "open": datetime.combine(day, time(9, 30), zone).isoformat(),
                "close": datetime.combine(day, time(15, 15), zone).isoformat(),
            } for day in days],
        } for product in ("T.CFE", "TL.CFE")
    }


def fixture_sessions(official, uid):
    day, = official.trading_days
    opened, closed = official.session_for_day(uid, day)
    return {
        "authority": "exchange_calendar",
        "source_key": "acceptance calendar fixture",
        "timezone": "Asia/Shanghai",
        "first_day": day.isoformat(), "last_day": day.isoformat(),
        "sessions": [{
            "day": day.isoformat(), "open": opened.isoformat(),
            "close": closed.isoformat(), "eligible": True,
        }],
    }


@pytest.mark.parametrize("product,month", [("T", "2403"), ("TL", "2406")])
def test_frozen_snapshot_reader_resolves_real_official_prices(tmp_path, monkeypatch, product, month):
    _minute, official, options, expected = real_settlement_catalog_input(product, month)
    uid = options["contract_uid"]
    instrument = f"{product}{month}.CFFEX"
    bounds = {key: options[key] for key in ("start_ns", "end_ns")}
    product_code = product + ".CFE"
    calendars = {product_code: fixture_sessions(official, uid)}
    reference, snapshot = write_rule_snapshot(tmp_path, monkeypatch, calendars)
    assert active_rule_ref() == reference
    pin = CatalogSettlementPin.from_manifest(
        replace(official, rule_set_ref=reference, rule_for_day=lambda uid, day:
            replace(official.rule_for_day(uid, day), rule_set_ref=reference)
        ).freeze_pin(contract_uid=uid, instrument_id=instrument, **bounds)
    )
    # Changing the active pointer cannot change a queued run's calendar.
    write_rule_snapshot(tmp_path, monkeypatch, {})
    assert active_rule_ref() != reference
    source = read_settlement_input(pin=pin, rule_set_ref=reference, **bounds)
    row, = source.records(contract_uid=uid, instrument_id=instrument, **bounds)
    assert row.settlement_price == expected
    assert row.timestamp_ns == bounds["end_ns"]
    assert row.rule_set_ref == reference
    with pytest.raises(ValueError, match="official calendar window"):
        read_settlement_input(
            pin=pin, rule_set_ref=reference,
            **{**bounds, "end_ns": bounds["end_ns"] - 1},
        )
    snapshot.write_bytes(b"{}")
    with pytest.raises(ValueError, match="frozen hash"):
        read_rule_snapshot(reference, frozenset({product_code}))


def test_local_provider_pins_real_treasury_rolls(tmp_path, monkeypatch):
    from datetime import date, datetime

    from scripts.data_dir import load_runtime_settings
    from sources.ContractLifecycle import lifecycle
    from sources.LocalCNFutures.settlement_plan import freeze_settlement_plan
    from tests.benchmarks.native_t_tl_job import source_binding
    from traderesearch_data.nautilus import CatalogHistoryRequirement
    from traderesearch_data.execution import (
        BoundBarInput, ServiceDeployment, offer_from_dict, requirement_from_dict,
    )

    metadata = Path(load_runtime_settings()["sqlite_db_path"]).expanduser()
    if not metadata.is_file():
        pytest.skip("read-only local contract lifecycle metadata unavailable")
    monkeypatch.setattr(lifecycle, "CACHE_DB_PATH", metadata)

    days = (date(2024, 2, 19), date(2024, 2, 20), date(2024, 2, 21))
    start_ns = int(datetime.fromisoformat("2024-02-19T06:30:00+00:00").timestamp()) * 10**9
    end_ns = int(datetime.fromisoformat("2024-02-21T02:30:00+00:00").timestamp()) * 10**9
    calendars = treasury_calendars(days)
    ref, _ = write_rule_snapshot(tmp_path, monkeypatch, calendars)
    binding, _ = source_binding("treasury-settlement-plan", start_ns=start_ns, end_ns=end_ns)
    target = ServiceDeployment(
        **binding["target"], service_id="tests", deployment_ref="fixture", test_types=("backtest",),
    )
    inputs = tuple(
        BoundBarInput(requirement_from_dict(row["requirement"]), target, offer_from_dict(row["offer"]))
        for row in binding["inputs"]
    )
    try:
        result = freeze_settlement_plan(
            inputs=inputs, start_ns=start_ns, end_ns=end_ns, max_instruments=8,
        )
    except FileNotFoundError:
        pytest.skip("real LocalCNFutures continuous data is unavailable")

    assert result["rule_set_ref"] == ref
    pins = result["settlement_inputs"]
    assert set(pins) == {"T2403.CFFEX", "T2406.CFFEX", "TL2403.CFFEX", "TL2406.CFFEX"}
    for identity, raw_pin in pins.items():
        pin = CatalogSettlementPin.from_manifest(raw_pin)
        assert pin.trading_days == ("2024-02-19", "2024-02-20")
        source = read_settlement_input(pin=pin, rule_set_ref=ref, start_ns=start_ns, end_ns=end_ns)
        assert source.freeze_pin(
            contract_uid=pin.contract_uid, instrument_id=identity,
            start_ns=start_ns, end_ns=end_ns,
        ) == raw_pin

    after_roll = int(datetime.fromisoformat("2024-02-21T01:30:00+00:00").timestamp()) * 10**9
    after_roll_inputs = tuple(
        replace(bound, requirement=replace(bound.requirement, start_ns=after_roll))
        for bound in inputs
    )
    no_history = freeze_settlement_plan(
        inputs=after_roll_inputs, start_ns=after_roll, end_ns=end_ns, max_instruments=8,
    )
    assert set(no_history["settlement_inputs"]) == {"T2406.CFFEX", "TL2406.CFFEX"}
    for raw_pin in no_history["settlement_inputs"].values():
        pin = CatalogSettlementPin.from_manifest(raw_pin)
        assert pin.trading_days == ()
        calendar_reader = read_settlement_input(
            pin=pin, rule_set_ref=ref, start_ns=after_roll, end_ns=end_ns,
        )
        assert calendar_reader.trading_days == frozenset()
    with_history = freeze_settlement_plan(
        inputs=after_roll_inputs, start_ns=after_roll, end_ns=end_ns, max_instruments=8,
        history_requirement=CatalogHistoryRequirement(trading_days=2),
    )
    assert set(with_history["settlement_inputs"]) == set(pins)

    with pytest.raises(ValueError, match="instrument budget"):
        freeze_settlement_plan(inputs=inputs, start_ns=start_ns, end_ns=end_ns, max_instruments=3)

    del calendars["T.CFE"]["sessions"][1]
    write_rule_snapshot(tmp_path, monkeypatch, calendars)
    with pytest.raises(ValueError, match="official settlement calendar does not cover"):
        freeze_settlement_plan(inputs=inputs, start_ns=start_ns, end_ns=end_ns, max_instruments=8)


def test_official_price_is_loaded_only_at_the_frozen_availability_time(tmp_path, monkeypatch):
    from datetime import datetime, timedelta

    from server.jobs.assurance import canonical_hash
    from sources.LocalCNFutures.settlement import settlement_input

    _minute, official, options, expected_price = real_settlement_catalog_input("T", "2403")
    uid = options["contract_uid"]
    calendar = fixture_sessions(official, uid)
    session, = calendar["sessions"]
    closed = datetime.fromisoformat(session["close"])
    delay = 12 * 60 * 10**9
    session["available_at"] = (closed + timedelta(minutes=12)).isoformat()
    reference, _ = write_rule_snapshot(tmp_path, monkeypatch, {"T.CFE": calendar}, version=2)
    calendars = read_rule_snapshot(reference, frozenset({"T.CFE"}))
    source = settlement_input(
        source_path=official.source_path, source_sha256=official.source_sha256,
        rule_set_ref=reference, calendars=calendars, trading_days=official.trading_days,
    )
    window = {"start_ns": options["start_ns"], "end_ns": options["end_ns"] + delay}
    pin = CatalogSettlementPin.from_manifest(source.freeze_pin(
        contract_uid=uid, instrument_id="T2403.CFFEX", **window,
    ))
    row, = source.records(contract_uid=uid, instrument_id="T2403.CFFEX", **window)
    assert row.settlement_price == expected_price
    assert row.timestamp_ns == options["end_ns"] + delay

    close_window = {**window, "end_ns": window["end_ns"] - 1}
    with pytest.raises(ValueError, match="official calendar window"):
        read_settlement_input(pin=pin, rule_set_ref=reference, **close_window)
    no_publications = replace(pin, trading_days=(), settlement_records_sha256=canonical_hash([]))
    close_source = read_settlement_input(pin=no_publications, rule_set_ref=reference, **close_window)
    assert not list(close_source.records(contract_uid=uid, instrument_id="T2403.CFFEX", **close_window))

    session["available_at"] = (closed - timedelta(seconds=1)).isoformat()
    invalid_ref, _ = write_rule_snapshot(tmp_path, monkeypatch, {"T.CFE": calendar}, version=2)
    with pytest.raises(ValueError, match="after the session close"):
        read_rule_snapshot(invalid_ref, frozenset({"T.CFE"}))


def test_contract_specific_calendar_separates_expiring_and_next_treasury_contracts(tmp_path, monkeypatch):
    from datetime import date, datetime
    from decimal import Decimal
    from zoneinfo import ZoneInfo

    import pyarrow.dataset as ds

    from sources.LocalCNFutures.settlement import settlement_input

    minute, official, options, _price = real_settlement_catalog_input("T", "2403")
    day = date(2024, 3, 8)
    zone = ZoneInfo("Asia/Shanghai")
    calendars = treasury_calendars((day,))
    instruments = {
        f"CFFEX|F|{code}|{month}": f"{code}{month}.CFFEX"
        for code in ("T", "TL") for month in ("2403", "2406")
    }
    for code in ("T", "TL"):
        calendar = calendars[f"{code}.CFE"]
        session, = calendar["sessions"]
        session["available_at"] = "2024-03-08T15:30:00+08:00"
        calendar["contract_sessions"] = {f"CFFEX|F|{code}|2403": [{
            **session, "close": "2024-03-08T11:30:00+08:00",
            "available_at": "2024-03-08T12:00:00+08:00",
        }]}
    reference, _ = write_rule_snapshot(tmp_path, monkeypatch, calendars, version=2)
    products = read_rule_snapshot(reference, frozenset(calendars))
    source = settlement_input(
        source_path=official.source_path, source_sha256=official.source_sha256,
        rule_set_ref=reference, calendars=products, trading_days=frozenset({day}),
    )
    opening = int(datetime(2024, 3, 8, 9, 30, tzinfo=zone).timestamp()) * 10**9
    noon = int(datetime(2024, 3, 8, 12, 0, tzinfo=zone).timestamp()) * 10**9
    afternoon = int(datetime(2024, 3, 8, 15, 30, tzinfo=zone).timestamp()) * 10**9
    pins = source.freeze_pins(instruments, start_ns=opening, end_ns=afternoon)
    expected = ds.dataset(official.source_path).to_table(
        columns=["CONTRACT_UID", "SETTLEMENT_PRICE"],
        filter=(ds.field("TRADING_DAY") == datetime(2024, 3, 8))
        & ds.field("CONTRACT_UID").isin(list(instruments)),
    )
    prices = {row["CONTRACT_UID"]: Decimal(str(row["SETTLEMENT_PRICE"])) for row in expected.to_pylist()}
    for uid, identity in instruments.items():
        calendar = products["TL.CFE" if "|TL|" in uid else "T.CFE"]
        expiring = uid.endswith("|2403")
        assert calendar.settlement_days(uid, opening, noon) == (frozenset({day}) if expiring else frozenset())
        pin = CatalogSettlementPin.from_manifest(pins[identity])
        provider = read_settlement_input(pin=pin, rule_set_ref=reference, start_ns=opening, end_ns=afternoon)
        row, = provider.records(contract_uid=uid, instrument_id=identity, start_ns=opening, end_ns=afternoon)
        assert row.timestamp_ns == (noon if expiring else afternoon)
        assert row.settlement_price == prices[uid]

    # A later publication may occur after the raw tape's afternoon rows.
    # The contract close still independently prevents replaying those rows.
    from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

    expired_uid = "CFFEX|F|T|2403"
    calendars["T.CFE"]["contract_sessions"][expired_uid][0]["available_at"] = "2024-03-08T15:30:00+08:00"
    later_ref, _ = write_rule_snapshot(tmp_path, monkeypatch, calendars, version=2)
    later = settlement_input(
        source_path=official.source_path, source_sha256=official.source_sha256,
        rule_set_ref=later_ref, calendars=read_rule_snapshot(later_ref, frozenset({"T.CFE"})),
        trading_days=frozenset({day}),
    )
    out = tmp_path / "conflicting-expiry-tape"
    with pytest.raises(ValueError, match="source Bar exceeds the frozen contract close"):
        stage_contract_minute_catalog(
            minute, out, settlement_input=later,
            **{**options, "start_ns": opening, "end_ns": afternoon},
        )
    assert not out.exists()

    wrong = calendars["T.CFE"]["contract_sessions"].pop("CFFEX|F|T|2403")
    calendars["T.CFE"]["contract_sessions"]["CFFEX|F|TL|2403"] = wrong
    wrong_ref, _ = write_rule_snapshot(tmp_path, monkeypatch, calendars, version=2)
    with pytest.raises(ValueError, match="belongs to another product"):
        read_rule_snapshot(wrong_ref, frozenset({"T.CFE"}))
