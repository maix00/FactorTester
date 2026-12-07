"""Stage bounded real contract samples from the configured LocalCNFutures source."""

from __future__ import annotations

import hashlib
from datetime import datetime, time
from decimal import Decimal
from itertools import islice
from pathlib import Path

import pytest

from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog
from server.services.nautilus_bridge.market_data import FuturesContractSpec, iter_minute_bars
from server.services.nautilus_bridge.replay.catalog_replay import ReplayInput
from sources.LocalCNFutures import SOURCE_DATA_DIR
from tests.nautilus_runtime import require_nautilus
from tests.nautilus_source_fixture import resolved_contract_minute_source


LOCAL_CNFUTURES_ROOT = Path(SOURCE_DATA_DIR)


def stage_real_contract_catalog(tmp_path, code="T", month="2403", count=8, *, batch_bars=3, **source_identity):
    source = LOCAL_CNFUTURES_ROOT / f"data_mink_product/CFFEX_F_{code}_{month}.parquet"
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


def real_settlement_catalog_input(product, month):
    from zoneinfo import ZoneInfo

    import pyarrow.dataset as ds

    from server.services.nautilus_bridge.market_data import DailySettlementRule
    from server.services.nautilus_bridge.settlement_input import SettlementCatalogInput
    from sources.LocalCNFutures import TERM_STRUCTURE_PATH

    require_nautilus()
    minute_path = LOCAL_CNFUTURES_ROOT / f"data_mink_product/CFFEX_F_{product}_{month}.parquet"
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
