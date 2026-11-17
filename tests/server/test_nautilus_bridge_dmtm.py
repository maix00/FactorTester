from datetime import date, datetime, time
from decimal import Decimal
import hashlib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from server.services.nautilus_bridge.replay.catalog_replay import ReplayInput
from server.services.nautilus_bridge.catalog import stage_contract_daily_catalog
from server.services.nautilus_bridge.market_data import FuturesContractSpec
from tests.nautilus_source_fixture import resolved_contract_minute_source
from tests.nautilus_catalog_probe import run_small_catalog_replay
from tests.nautilus_runtime import require_nautilus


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
        session_for_day=lambda day: (
            datetime.combine(day, time(9, 30)),
            datetime.combine(day, time(15, 0)),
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
        session_for_day=lambda day: (
            datetime.combine(day, time(9, 30)),
            datetime.combine(day, time(15, 0)),
        ),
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
            session_for_day=lambda day: (
                datetime.combine(day, time(9, 30)),
                datetime.combine(day, time(15, 0)),
            ),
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


def _real_settlement_catalog_input(product, month):
    from pathlib import Path
    from zoneinfo import ZoneInfo

    import pyarrow.dataset as ds

    from server.services.nautilus_bridge.market_data import DailySettlementRule, iter_minute_bars
    from server.services.nautilus_bridge.settlement_input import SettlementCatalogInput
    from sources.LocalCNFutures import TERM_STRUCTURE_PATH
    from tests.server.test_nautilus_catalog_replay import ROOT

    require_nautilus()
    minute_path = ROOT / f"data_mink_product/CFFEX_F_{product}_{month}.parquet"
    daily_path = Path(TERM_STRUCTURE_PATH)
    if not minute_path.is_file() or not daily_path.is_file():
        pytest.skip("read-only local T/TL minute or settlement source unavailable")
    first_bar = next(iter_minute_bars(minute_path, batch_size=4))
    uid = f"CFFEX|F|{product}|{month}"
    day = first_bar.trading_day
    zone = ZoneInfo("Asia/Shanghai")
    close = datetime.combine(day, time(15), tzinfo=zone)
    end_ns = int(close.timestamp()) * 1_000_000_000
    daily = ds.dataset(daily_path)
    rows = daily.to_table(
        columns=["SETTLEMENT_PRICE"],
        filter=(ds.field("CONTRACT_UID") == uid) & (ds.field("TRADING_DAY") == datetime.combine(day, time())),
    ).column("SETTLEMENT_PRICE")
    assert len(rows) == 1
    expected_price = Decimal(str(rows[0].as_py()))
    spec = FuturesContractSpec(
        f"{product}{month}", "CFFEX", product, Decimal("0.005"), 3, Decimal("10000"),
        "CNY", 1, 2_000_000_000_000_000_000, Decimal("0.02"),
        Decimal("0.02"), "fixture instrument metadata", resolved_contract_minute_source(),
    )
    with daily_path.open("rb") as handle:
        daily_sha = hashlib.file_digest(handle, "sha256").hexdigest()
    rule = DailySettlementRule(
        True, "settlement_price", time(15), "Asia/Shanghai",
        "exchange_calendar", "fixture:CFFEX:session-close", "fixture:rules-v1",
    )
    official = SettlementCatalogInput(
        source_path=daily_path, source_sha256=daily_sha, rule_set_ref=rule.rule_set_ref,
        product_codes=frozenset({f"{product}.CFE"}),
        trading_days=frozenset({day}),
        rule_for_day=lambda uid, day: rule,
        session_for_day=lambda uid, day: (datetime.combine(day, time(9, 30), tzinfo=zone), close),
    )
    options = dict(
        contract_uid=uid, instrument_spec=spec, start_ns=first_bar.clock.interval_end_ns,
        end_ns=end_ns, max_bars=300,
    )
    return minute_path, official, options, expected_price


@pytest.mark.parametrize("product,month", [("T", "2403"), ("TL", "2406")])
def test_real_minute_catalog_uses_distinct_daily_settlement_source(tmp_path, product, month):
    from dataclasses import replace

    from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

    minute_path, official, options, expected_price = _real_settlement_catalog_input(product, month)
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
