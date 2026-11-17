from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
import hashlib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from server.services.nautilus_bridge.replay.catalog_replay import ReplayInput
from server.services.nautilus_bridge.catalog import stage_contract_daily_catalog
from server.services.nautilus_bridge.market_data import DailySettlementRule, FuturesContractSpec
from server.services.nautilus_bridge.settlement_input import SettlementCatalogInput
from tests.nautilus_source_fixture import resolved_contract_minute_source
from tests.nautilus_catalog_fixture import real_settlement_catalog_input
from tests.nautilus_catalog_probe import run_small_catalog_replay
from tests.nautilus_runtime import require_nautilus


def _session(day):
    return datetime.combine(day, time(9, 30)), datetime.combine(day, time(15))


def _official_settlements(source, days):
    rule = DailySettlementRule(
        True, "settlement_price", time(15), "Asia/Shanghai", "exchange_calendar",
        "fixture:session-close", "fixture:rules-v1",
    )
    with source.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return SettlementCatalogInput(
        source_path=source, source_sha256=digest, rule_set_ref=rule.rule_set_ref,
        product_codes=frozenset({"T"}), trading_days=frozenset(days),
        rule_for_day=lambda uid, day: rule, session_for_day=lambda uid, day: _session(day),
    )


def test_batch_settlement_pins_match_receipts_with_one_source_digest(tmp_path, monkeypatch):
    from dataclasses import replace

    from server.jobs.assurance import canonical_hash
    from server.services.nautilus_bridge.settlement_input import settlement_record_payload

    path = tmp_path / "daily.parquet"
    days = [date(2024, 1, 2), date(2024, 1, 3)]
    instruments = {"CFFEX|F|T|2403": "T2403.CFFEX", "CFFEX|F|TL|2406": "TL2406.CFFEX"}
    pq.write_table(pa.Table.from_pylist([
        {"TRADING_DAY": day, "PRODUCT": code, "CONTRACT_UID": uid, "SETTLEMENT_PRICE": 102 + index}
        for index, day in enumerate(days)
        for uid, code in zip(instruments, ("T", "TL"), strict=True)
    ]), path)
    settlement = replace(_official_settlements(path, days), product_codes=frozenset({"T", "TL"}))
    bounds = {"start_ns": 0, "end_ns": 2_000_000_000_000_000_000}
    expected = {}
    for uid, instrument in instruments.items():
        rows = [
            settlement_record_payload(uid, row.trading_day, row.timestamp_ns, row.settlement_price)
            for row in settlement.records(contract_uid=uid, instrument_id=instrument, **bounds)
        ]
        expected[instrument] = {
            "contract_uid": uid, "source_sha256": settlement.source_sha256,
            "trading_days": [day.isoformat() for day in days],
            "settlement_records_sha256": canonical_hash(rows),
        }
    calls = []
    original_digest = hashlib.file_digest

    def count_digest(*args, **kwargs):
        calls.append(1)
        return original_digest(*args, **kwargs)

    monkeypatch.setattr(hashlib, "file_digest", count_digest)
    assert settlement.freeze_pins(instruments, **bounds) == expected
    assert len(calls) == 1

    staggered_days = {
        uid: frozenset({day}) for uid, day in zip(instruments, days, strict=True)
    }
    staggered = settlement.freeze_pins(
        instruments, trading_days_by_contract=staggered_days, **bounds,
    )
    assert len(calls) == 2
    for uid, instrument in instruments.items():
        separate = replace(settlement, trading_days=staggered_days[uid])
        assert staggered[instrument] == separate.freeze_pin(
            contract_uid=uid, instrument_id=instrument, **bounds,
        )

    with pytest.raises(ValueError, match="within the frozen calendar"):
        settlement.freeze_pins(
            instruments, trading_days_by_contract={next(iter(instruments)): frozenset(days)},
            **bounds,
        )

    with pytest.raises(ValueError, match="CFFEX[|]F[|]TF[|]2403: missing official settlement"):
        settlement.freeze_pins({**instruments, "CFFEX|F|TF|2403": "TF2403.CFFEX"}, **bounds)


@pytest.mark.parametrize("settlement_enabled", [False, True])
def test_daily_settlement_events_require_explicit_instrument_policy(
    tmp_path, settlement_enabled,
):
    require_nautilus()
    source = tmp_path / "daily.parquet"
    pq.write_table(pa.Table.from_pylist([
        {"TRADING_DAY": date(2024, 1, 2), "PRODUCT": "T",
         "CONTRACT": "T2403.CFE", "CONTRACT_UID": "CFFEX|F|T|2403",
         "OPEN": 102.9, "HIGH": 103.0, "LOW": 102.8, "CLOSE": 102.95,
         "VOLUME": 1000.0, "OPEN_INTEREST": 180000.0,
         "SETTLEMENT_PRICE": 102.94},
        {"TRADING_DAY": date(2024, 1, 3), "PRODUCT": "T",
         "CONTRACT": "T2403.CFE", "CONTRACT_UID": "CFFEX|F|T|2403",
         "OPEN": 102.95, "HIGH": 103.1, "LOW": 102.9, "CLOSE": 103.05,
         "VOLUME": 1100.0, "OPEN_INTEREST": 181000.0,
         "SETTLEMENT_PRICE": 103.04},
    ]), source)
    spec = FuturesContractSpec(
        "T2403", "CFFEX", "T", Decimal("0.005"), 3, Decimal("10000"),
        "CNY", 1, 2_000_000_000_000_000_000, Decimal("0.02"),
        Decimal("0.02"), "test-only fixture", resolved_contract_minute_source(),
    )
    target = tmp_path / "catalog"
    stage_contract_daily_catalog(
        source, target, contract_uid="CFFEX|F|T|2403",
        instrument_spec=spec, start_ns=0, end_ns=2_000_000_000_000_000_000,
        product_codes={"T"},
        session_for_day=_session,
        settlement_input=(
            _official_settlements(source, (date(2024, 1, 2), date(2024, 1, 3)))
            if settlement_enabled else None
        ),
        batch_bars=1, bundle_id="Local", bundle_version="1",
        bundle_fingerprint="sha256:" + "c" * 64,
        member_id="LocalCNFuturesContractDAY1",
    )
    receipt = run_small_catalog_replay(
        (ReplayInput(target, "CFFEX|F|T|2403"),),
        tmp_path / "out", max_input_bars=2,
        daily_settlement_instrument_ids=(
            ("T2403.CFFEX",) if settlement_enabled else ()
        ),
    )
    assert receipt.source_inputs == ({
        "bundle_id": "Local", "bundle_version": "1",
        "bundle_fingerprint": "sha256:" + "c" * 64,
        "member_id": "LocalCNFuturesContractDAY1",
        "contract_uid": "CFFEX|F|T|2403",
        "signal_product_ref": "",
        "series_ref": "",
        "price_basis": "",
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
    },)
    assert receipt.input_bars == 2
    assert receipt.native_settlements == (2 if settlement_enabled else 0)
    assert receipt.native_iterations == 2 + (2 if settlement_enabled else 0)
    if not settlement_enabled:
        with pytest.raises(ValueError, match="no frozen official settlement input"):
            run_small_catalog_replay(
                (ReplayInput(target, "CFFEX|F|T|2403"),), tmp_path / "invalid",
                max_input_bars=2, daily_settlement_instrument_ids=("T2403.CFFEX",),
            )


def test_daily_settlement_posts_pnl_and_revalues_margin_on_open_position(tmp_path):
    import json
    from datetime import timedelta
    import pandas as pd

    require_nautilus()
    source = tmp_path / "daily.parquet"
    rows = []
    for index, day in enumerate([date(2024, 1, 2) + timedelta(days=offset) for offset in range(6)]):
        rows.append({
            "TRADING_DAY": day, "PRODUCT": "T", "CONTRACT": "T2403.CFE",
            "CONTRACT_UID": "CFFEX|F|T|2403",
            "OPEN": round(102.9 + index * 0.1, 3),
            "HIGH": round(103.0 + index * 0.1, 3),
            "LOW": round(102.8 + index * 0.1, 3),
            "CLOSE": round(102.95 + index * 0.1, 3),
            "VOLUME": 1000.0 + index, "OPEN_INTEREST": 180000.0 + index,
            "SETTLEMENT_PRICE": round(102.94 + index * 0.1, 3),
        })
    pq.write_table(pa.Table.from_pylist(rows), source)
    spec = FuturesContractSpec(
        "T2403", "CFFEX", "T", Decimal("0.005"), 3, Decimal("10000"),
        "CNY", 1, 2_000_000_000_000_000_000, Decimal("0.02"),
        Decimal("0.02"), "test-only fixture", resolved_contract_minute_source(),
    )
    target = tmp_path / "catalog"
    stage_contract_daily_catalog(
        source, target, contract_uid="CFFEX|F|T|2403",
        instrument_spec=spec, start_ns=0, end_ns=2_000_000_000_000_000_000,
        product_codes={"T"},
        session_for_day=_session,
        settlement_input=_official_settlements(source, (row["TRADING_DAY"] for row in rows)),
        batch_bars=1,
    )
    output = tmp_path / "out"
    receipt = run_small_catalog_replay(
        (ReplayInput(target, "CFFEX|F|T|2403"),), output,
        max_input_bars=6, max_replay_days=6, synthetic_order_probe=True,
        daily_settlement_instrument_ids=("T2403.CFFEX",),
        report_outputs=frozenset({"backtest_positions", "backtest_account"}),
    )
    assert receipt.native_settlements == 6
    positions = pd.read_csv(output / "positions.csv")
    events = positions.loc[0, "adjustments"]
    try:
        parsed = json.loads(events)
    except json.JSONDecodeError:
        import ast
        parsed = ast.literal_eval(events)
    adjustments = [item for item in parsed if item["type"] == "PositionAdjusted"]
    assert [item["adjustment_type"] for item in adjustments] == ["DAILY_SETTLEMENT"] * 3
    assert [item["pnl_change"] for item in adjustments] == [
        "400.00 CNY", "1000.00 CNY", "1000.00 CNY",
    ]
    timestamps = [int(item["ts_event"]) for item in adjustments]
    assert timestamps == sorted(timestamps)
    assert len(set(timestamps)) == 3
    assert positions.loc[0, "realized_pnl"] == "3000.00 CNY"
    account = pd.read_csv(output / "account.csv")
    assert account.iloc[-1]["total"] == 1003000.0
    margins = [
        item["maintenance"]
        for value in account["margins"]
        if isinstance(value, str) and "T2403.CFFEX" in value
        for item in __import__("ast").literal_eval(value)
    ]
    assert "2062.00" in margins and "2066.80" in margins


def test_live_source_change_between_runs_is_not_rejected(tmp_path):
    require_nautilus()
    rows = [
        {"TRADING_DAY": date(2024, 1, 2), "PRODUCT": "T",
         "CONTRACT": "T2403.CFE", "CONTRACT_UID": "CFFEX|F|T|2403",
         "OPEN": 102.9, "HIGH": 103.0, "LOW": 102.8, "CLOSE": 102.95,
         "VOLUME": 1000.0, "OPEN_INTEREST": 180000.0,
         "SETTLEMENT_PRICE": 102.94},
        {"TRADING_DAY": date(2024, 1, 3), "PRODUCT": "T",
         "CONTRACT": "T2403.CFE", "CONTRACT_UID": "CFFEX|F|T|2403",
         "OPEN": 102.95, "HIGH": 103.1, "LOW": 102.9, "CLOSE": 103.05,
         "VOLUME": 1100.0, "OPEN_INTEREST": 181000.0,
         "SETTLEMENT_PRICE": 103.04},
    ]
    spec = FuturesContractSpec(
        "T2403", "CFFEX", "T", Decimal("0.005"), 3, Decimal("10000"),
        "CNY", 1, 2_000_000_000_000_000_000, Decimal("0.02"),
        Decimal("0.02"), "test-only fixture", resolved_contract_minute_source(),
    )
    fingerprint = "sha256:" + "d" * 64
    receipts = []
    for index, settlement in enumerate((102.94, 105.0)):
        changed = [dict(row) for row in rows]
        changed[0]["SETTLEMENT_PRICE"] = settlement
        source = tmp_path / f"daily-{index}.parquet"
        pq.write_table(pa.Table.from_pylist(changed), source)
        target = tmp_path / f"catalog-{index}"
        stage_contract_daily_catalog(
            source, target, contract_uid="CFFEX|F|T|2403",
            instrument_spec=spec, start_ns=0, end_ns=2_000_000_000_000_000_000,
            product_codes={"T"},
            session_for_day=_session,
            settlement_input=_official_settlements(source, (row["TRADING_DAY"] for row in rows)),
            batch_bars=1, bundle_id="Local", bundle_version="1",
            bundle_fingerprint=fingerprint,
            member_id="LocalCNFuturesContractDAY1",
        )
        receipts.append(run_small_catalog_replay(
            (ReplayInput(target, "CFFEX|F|T|2403"),),
            tmp_path / f"out-{index}", max_input_bars=2,
            daily_settlement_instrument_ids=("T2403.CFFEX",),
        ))
    assert [item.native_settlements for item in receipts] == [2, 2]
    first_source, second_source = (item.source_inputs[0] for item in receipts)
    assert first_source["bundle_id"] == second_source["bundle_id"] == "Local"
    assert first_source["member_id"] == second_source["member_id"] == "LocalCNFuturesContractDAY1"
    assert first_source["source_sha256"] != second_source["source_sha256"]


@pytest.mark.parametrize("product,month", [("T", "2403"), ("TL", "2406")])
def test_real_minute_catalog_uses_distinct_daily_settlement_source(tmp_path, product, month):
    from dataclasses import replace

    from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

    minute_path, official, options, expected_price = real_settlement_catalog_input(product, month)
    uid = options["contract_uid"]
    day, = official.trading_days
    target = tmp_path / "with-official-settlement"
    receipt = stage_contract_minute_catalog(
        minute_path, target, settlement_input=official, **options,
    )
    assert receipt.source_sha256 != official.source_sha256
    assert receipt.settlement_input == official.manifest()
    record, = receipt.settlement_records
    assert record["event_ns"] == options["end_ns"]
    assert record["trading_day"] == day.isoformat()
    assert Decimal(record["settlement_price"]) == expected_price
    replay = run_small_catalog_replay(
        (ReplayInput(target, uid),), tmp_path / "replay", max_input_bars=300,
        daily_settlement_instrument_ids=(receipt.instrument_id,),
    )
    assert replay.native_settlements == 1
    assert replay.native_iterations == receipt.selected_count + 1

    invalid = tmp_path / "bad-rule"
    with pytest.raises(ValueError, match="rule differs from its frozen reference"):
        stage_contract_minute_catalog(
            minute_path, invalid, settlement_input=replace(official, rule_set_ref="fixture:changed"),
            **options,
        )
    assert not invalid.exists()


@pytest.mark.parametrize("product,month", [("T", "2403"), ("TL", "2406")])
def test_localcn_bound_provider_stages_real_official_settlement(tmp_path, monkeypatch, product, month):
    import json
    from dataclasses import replace
    from types import SimpleNamespace

    from sources.LocalCNFutures import nautilus_catalog
    from traderesearch_data.nautilus import CatalogLoadRequest, CatalogSettlementPin

    minute_source, official, options, price = real_settlement_catalog_input(product, month)
    uid = options["contract_uid"]
    instrument_id = f"{product}{month}.CFFEX"
    bounds = {key: options[key] for key in ("start_ns", "end_ns")}
    pin = CatalogSettlementPin.from_manifest(official.freeze_pin(
        contract_uid=uid, instrument_id=instrument_id, **bounds,
    ))
    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
        bundle_id="Local", bundle_version="test", bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesContractMIN1",
        related_members=("FieldHistory:market_rules:exchange",),
        staging_requests=(), start_utc="", end_utc="", target_root=tmp_path / "catalogs",
        max_input_bars=300, settlement_inputs={instrument_id: pin},
        performance_start_ns=bounds["start_ns"] + 1,
        settlement_rule_set_ref=official.rule_set_ref,
        settlement_input_provider="fixture.settlements:resolve",
        **bounds,
    )
    calls = []

    def resolve(**kwargs):
        calls.append(kwargs)
        return official

    monkeypatch.setattr(nautilus_catalog, "import_module", lambda name: (
        SimpleNamespace(resolve=resolve) if name == "fixture.settlements" else pytest.fail(name)
    ))
    monkeypatch.setattr(nautilus_catalog, "find_contract_product", lambda _: SimpleNamespace(get_parent_product=lambda: None))
    monkeypatch.setattr(nautilus_catalog, "_physical_lifecycle", lambda _: {})
    monkeypatch.setattr(nautilus_catalog, "instrument_fields", lambda _: {"multiplier": 10000, "price_increment": 0.005})
    monkeypatch.setattr(nautilus_catalog, "build_contract_spec", lambda *_args, **_kwargs: options["instrument_spec"])
    monkeypatch.setattr(nautilus_catalog, "contract_data_path_for", lambda *_: minute_source)

    catalog, = nautilus_catalog._stage_contract_catalogs(request, (uid,)).values()
    receipt = json.loads((Path(catalog["catalog_dir"]) / "factor_tester_catalog_receipt.json").read_text())
    assert receipt["settlement_input"] == official.manifest()
    assert Decimal(receipt["settlement_records"][0]["settlement_price"]) == price
    assert calls == [{
        "pin": pin, "rule_set_ref": official.rule_set_ref,
        "start_ns": request.performance_start_ns, "end_ns": bounds["end_ns"],
    }]

    drift = replace(pin, settlement_records_sha256="b" * 64)
    changed = replace(request, target_root=tmp_path / "drift", settlement_inputs={instrument_id: drift})
    with pytest.raises(ValueError, match="staged settlement records differ"):
        nautilus_catalog._stage_contract_catalogs(changed, (uid,))
    assert not list(changed.target_root.iterdir())


@pytest.mark.parametrize("product,month", [("T", "2403"), ("TL", "2406")])
def test_official_settlement_cannot_precede_real_last_minute_bar(tmp_path, product, month):
    from dataclasses import replace

    from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

    minute_path, official, options, _price = real_settlement_catalog_input(product, month)
    day, = official.trading_days
    uid = options["contract_uid"]
    opened, close = official.session_for_day(uid, day)
    early_close = close.replace(hour=14, minute=59)
    early_rule = replace(official.rule_for_day(uid, day), close_time=early_close.time())
    target = tmp_path / "misordered-official-settlement"

    with pytest.raises(ValueError, match="settlement precedes the final source Bar"):
        stage_contract_minute_catalog(
            minute_path, target,
            settlement_input=replace(
                official,
                rule_for_day=lambda _uid, _day: early_rule,
                session_for_day=lambda _uid, _day: (opened, early_close),
            ),
            **options,
        )

    assert not target.exists()
    assert not list(tmp_path.iterdir())


def test_replay_checks_native_settlement_price_even_with_matching_file_digest(tmp_path):
    import json

    require_nautilus()
    from nautilus_trader.model import InstrumentClose, InstrumentCloseType, InstrumentId, Price
    from nautilus_trader.persistence import ParquetDataCatalog
    from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

    minute_path, official, options, expected_price = real_settlement_catalog_input("T", "2403")
    target = tmp_path / "catalog"
    receipt = stage_contract_minute_catalog(
        minute_path, target, settlement_input=official, **options,
    )
    receipt_path = target / "factor_tester_catalog_receipt.json"
    payload = json.loads(receipt_path.read_text())
    entry, = (item for item in payload["catalog_files"] if item["type_name"] == "InstrumentClose")
    (target / entry["path"]).unlink()
    timestamp = receipt.settlement_records[0]["event_ns"]
    catalog = ParquetDataCatalog(str(target))
    path = catalog.write_instrument_closes([InstrumentClose(
        InstrumentId.from_str(receipt.instrument_id),
        Price.from_str(f"{expected_price + Decimal('0.005'):.3f}"),
        InstrumentCloseType.DAILY_SETTLEMENT, timestamp, timestamp,
    )])
    replacement = target / path
    entry.update(
        path=replacement.relative_to(target).as_posix(),
        bytes=replacement.stat().st_size,
        sha256=hashlib.sha256(replacement.read_bytes()).hexdigest(),
    )
    receipt_path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="native settlement events differ from the frozen receipt"):
        run_small_catalog_replay(
            (ReplayInput(target, options["contract_uid"]),), tmp_path / "replay",
            max_input_bars=300, daily_settlement_instrument_ids=(receipt.instrument_id,),
        )


def test_settlement_digest_reuse_is_scoped_and_detects_same_size_replacement(tmp_path, monkeypatch):
    import os

    from server.services.nautilus_bridge.settlement_input import (
        settlement_digest_scope, settlement_source_digest,
    )

    path = tmp_path / "settlements.parquet"
    path.write_bytes(b"first")
    original = hashlib.file_digest
    calls = []

    def count_digest(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(hashlib, "file_digest", count_digest)
    with settlement_digest_scope():
        first = settlement_source_digest(path)
        assert settlement_source_digest(path) == first
        assert len(calls) == 1
        before = path.stat()
        path.write_bytes(b"other")
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert settlement_source_digest(path) != first
        assert len(calls) == 2
    assert settlement_source_digest(path) != first
    assert len(calls) == 3


@pytest.mark.parametrize("transport", ["catalog", "shared"])
def test_expiring_treasury_catalog_replays_final_session_close_without_settlement(tmp_path, transport):
    from zoneinfo import ZoneInfo

    from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

    minute, _official, options, _price = real_settlement_catalog_input("T", "2403")
    zone = ZoneInfo("Asia/Shanghai")
    day = date(2024, 3, 8)
    start = int(datetime.combine(day, time(9, 30), zone).timestamp()) * 10**9
    close = int(datetime.combine(day, time(11, 30), zone).timestamp()) * 10**9
    end = int(datetime.combine(day, time(15, 15), zone).timestamp()) * 10**9
    target = tmp_path / "expiry-catalog"
    receipt = stage_contract_minute_catalog(
        minute, target, trading_end_ns=close,
        **{**options, "start_ns": start, "end_ns": end},
    )
    assert receipt.last_available_ns == receipt.trading_end_ns == close
    assert receipt.selected_count == 120
    assert not receipt.settlement_input
    assert len([entry for entry in receipt.catalog_files if entry["type_name"] == "InstrumentStatus"]) == 1
    result = run_small_catalog_replay(
        (ReplayInput(target, options["contract_uid"]),),
        tmp_path / "out", input_transport=transport,
    )
    assert result.input_bars == 120
    assert result.native_iterations == 121
    assert result.native_settlements == 0
