"""Native catalog conversion against tiny real T/TL windows."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from dataclasses import replace
from itertools import islice
from pathlib import Path

import pytest

from server.services.nautilus_bridge.catalog import (
    load_catalog_settlement_records, stage_contract_daily_catalog,
    stage_contract_minute_catalog, stage_signal_minute_catalog,
    SignalCatalogWriteRequest, stage_signal_minute_catalog_group,
)
from server.services.nautilus_bridge.market_data import (
    FuturesContractSpec,
    iter_minute_bars,
)
from traderesearch_data.nautilus import ContinuousAdjustmentPolicy
from tests.nautilus_runtime import require_nautilus
from tests.nautilus_source_fixture import resolved_contract_minute_source

ROOT = Path("/Users/maxdeux/Documents/GTHT/data/sources/LocalCNFutures")


@pytest.mark.parametrize(
    ("code", "month", "tick", "precision"),
    [("T", "2403", "0.005", 3), ("TL", "2406", "0.01", 2)],
)
def test_real_three_bar_native_catalog_readback_and_receipt(
    tmp_path, code, month, tick, precision
):
    require_nautilus()
    pytest.importorskip("pyarrow")
    from nautilus_trader.persistence import ParquetDataCatalog

    source = ROOT / f"data_mink_product/CFFEX_F_{code}_{month}.parquet"
    if not source.is_file():
        pytest.skip("read-only local T/TL source unavailable")
    bars = list(islice(iter_minute_bars(source, batch_size=2), 3))
    assert len(bars) == 3
    uid = f"CFFEX|F|{code}|{month}"
    spec = FuturesContractSpec(
        instrument_code=f"{code}{month}", venue="CFFEX", underlying=code,
        price_increment=Decimal(tick), price_precision=precision,
        multiplier=Decimal("10000"), currency="CNY",
        activation_ns=1, expiration_ns=2_000_000_000_000_000_000,
        margin_init=Decimal("0.02"), margin_maint=Decimal("0.02"),
        provenance="test-only fixture; actual exchange specs not established",
        resolved_source=resolved_contract_minute_source(),
    )
    target = tmp_path / "catalog"
    receipt = stage_contract_minute_catalog(
        source, target, contract_uid=uid, instrument_spec=spec,
        start_ns=bars[0].clock.interval_end_ns,
        end_ns=bars[-1].clock.interval_end_ns,
        batch_bars=2, max_bars=3,
    )
    assert receipt.selected_count == 3
    assert receipt.first_event_ns == bars[0].clock.interval_end_ns
    assert receipt.last_event_ns == bars[-1].clock.interval_end_ns
    assert receipt.process_peak_rss_bytes > 0
    assert len(receipt.source_sha256) == len(receipt.selected_bars_sha256) == 64
    assert receipt.max_batch_bars == 2
    assert receipt.source_ordinal_start == bars[0].row_number - 1
    clock = hashlib.sha256()
    for bar in bars:
        clock.update(bar.clock.interval_end_ns.to_bytes(8, 'big', signed=True))
    assert receipt.selected_clock_sha256 == clock.hexdigest()
    assert json.loads((target / "factor_tester_catalog_receipt.json").read_text())[
        "source_sha256"
    ] == receipt.source_sha256
    for item in receipt.catalog_files:
        path = target / item["path"]
        assert path.stat().st_size == item["bytes"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"]
    catalog = ParquetDataCatalog(str(target))
    readback = catalog.query_bars(identifiers=[receipt.bar_type])
    assert len(readback) == 3
    assert [Decimal(str(bar.high)) for bar in readback] == [bar.high for bar in bars]
    assert [bar.ts_event for bar in readback] == [bar.clock.interval_end_ns for bar in bars]
    suffix = stage_contract_minute_catalog(
        source, tmp_path / 'suffix-catalog', contract_uid=uid, instrument_spec=spec,
        start_ns=bars[1].clock.interval_end_ns, end_ns=bars[-1].clock.interval_end_ns,
        batch_bars=2, max_bars=2,
    )
    assert suffix.source_ordinal_start == bars[1].row_number - 1
    assert suffix.selected_clock_sha256 != receipt.selected_clock_sha256
    with pytest.raises(FileExistsError):
        stage_contract_minute_catalog(
            source, target, contract_uid=uid, instrument_spec=spec,
            start_ns=bars[0].clock.interval_end_ns,
            end_ns=bars[-1].clock.interval_end_ns,
        )


@pytest.mark.parametrize(("code", "month"), [("T", "2403"), ("TL", "2406")])
def test_real_signal_catalog_preserves_source_ordinal_and_clock(tmp_path, code, month):
    from dataclasses import replace

    require_nautilus()
    source = ROOT / f"data_mink_product/CFFEX_F_{code}_{month}.parquet"
    if not source.is_file():
        pytest.skip("read-only local T/TL source unavailable")
    bars = [replace(bar, continuous_product=(
        f"Product/Futures/CNFutures/_products/{code}.CFE/"
        "_series/primary_causal_back_adjusted"
    )) for bar in islice(iter_minute_bars(source, batch_size=2), 3)]
    target = tmp_path / f"signal-{code}"
    receipt = stage_signal_minute_catalog(
        source, target,
        signal_product_ref=f"Local/LocalCNFuturesMIN1@1/{code}/causal",
        series_ref=bars[0].continuous_product,
        price_basis="causal_back_adjusted", bars=iter(bars),
        max_bars=3, batch_bars=2, bundle_id="Local", bundle_version="1",
        bundle_fingerprint="sha256:" + "a" * 64, member_id="LocalCNFuturesMIN1",
    )
    expected_clock = hashlib.sha256()
    for bar in bars:
        expected_clock.update(bar.clock.interval_end_ns.to_bytes(8, "big", signed=True))
    assert receipt.selected_count == len(bars)
    assert receipt.source_ordinal_start == bars[0].row_number - 1
    assert receipt.selected_clock_sha256 == expected_clock.hexdigest()
    assert sum(item["bar_count"] for item in receipt.session_summaries) == len(bars)
    assert not hasattr(receipt, "contract_uid")
    from nautilus_trader.persistence import ParquetDataCatalog
    catalog = ParquetDataCatalog(str(target))
    assert len(catalog.query_bars(identifiers=[receipt.bar_type])) == len(bars)


def test_real_signal_catalog_group_stages_two_bases_from_one_source(tmp_path):
    require_nautilus()
    pytest.importorskip("pyarrow")
    from nautilus_trader.persistence import ParquetDataCatalog

    source = ROOT / "data_mink_product/CFFEX_F_T_2403.parquet"
    if not source.is_file():
        pytest.skip("read-only local T source unavailable")
    raw_bars = list(islice(iter_minute_bars(source, batch_size=2), 3))
    assert len(raw_bars) == 3
    raw_ref = "Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw"
    causal_ref = (
        "Product/Futures/ContinuousSeries/_products/"
        "T.CFE::primary_causal_back_adjusted"
    )
    rows = []
    for bar in raw_bars:
        raw = replace(bar, continuous_product=raw_ref)
        causal = replace(
            bar, continuous_product=causal_ref,
            open=bar.open * 2, high=bar.high * 2,
            low=bar.low * 2, close=bar.close * 2,
        )
        rows.append((raw, causal))
    raw_target, causal_target = tmp_path / "raw", tmp_path / "causal"
    requests = (
        SignalCatalogWriteRequest(
            raw_target, "node/Local/minute/primary_raw", raw_ref, "raw",
            bundle_id="Local", bundle_version="1",
            bundle_fingerprint="sha256:" + "a" * 64,
            member_id="LocalCNFuturesMIN1",
            adjustment_policy=ContinuousAdjustmentPolicy.raw(),
        ),
        SignalCatalogWriteRequest(
            causal_target, "node/Local/minute/primary_causal", causal_ref,
            "causal_back_adjusted", bundle_id="Local", bundle_version="1",
            bundle_fingerprint="sha256:" + "a" * 64,
            member_id="LocalCNFuturesMIN1",
            adjustment_policy=ContinuousAdjustmentPolicy.causal(),
        ),
    )

    receipts = stage_signal_minute_catalog_group(
        source, requests, iter(rows), max_bars=3, max_total_bars=6,
        batch_bars=2,
    )

    assert len(receipts) == 2
    assert [item.selected_count for item in receipts] == [3, 3]
    assert receipts[0].source_sha256 == receipts[1].source_sha256
    assert [item.series_ref for item in receipts] == [raw_ref, causal_ref]
    assert receipts[0].adjustment_policy == ContinuousAdjustmentPolicy.raw()
    assert all(item.source_ordinal_start == raw_bars[0].row_number - 1 for item in receipts)
    assert all(not hasattr(item, "contract_uid") for item in receipts)
    assert not list(tmp_path.glob(".*-staging-*"))
    raw_catalog = ParquetDataCatalog(str(raw_target))
    causal_catalog = ParquetDataCatalog(str(causal_target))
    raw_readback = raw_catalog.query_bars(identifiers=[receipts[0].bar_type])
    causal_readback = causal_catalog.query_bars(identifiers=[receipts[1].bar_type])
    assert [Decimal(str(item.close)) for item in raw_readback] == [bar.close for bar in raw_bars]
    assert [Decimal(str(item.close)) for item in causal_readback] == [bar.close * 2 for bar in raw_bars]


def test_daily_catalog_uses_trading_day_labels_and_exchange_close(tmp_path):
    require_nautilus()
    pytest.importorskip("pyarrow")
    import pyarrow as pa
    import pyarrow.parquet as pq
    from datetime import date, datetime, time
    from nautilus_trader.persistence import ParquetDataCatalog

    source = tmp_path / "term.parquet"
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
    target = tmp_path / "daily-catalog"
    bundle_fingerprint = "sha256:" + "a" * 64
    receipt = stage_contract_daily_catalog(
        source, target, contract_uid="CFFEX|F|T|2403", instrument_spec=spec,
        start_ns=0, end_ns=2_000_000_000_000_000_000,
        product_codes={"T"},
        session_for_day=lambda day: (
            datetime.combine(day, time(9, 30)), datetime.combine(day, time(15, 0))
        ),
        batch_bars=1, bundle_id="Local", bundle_version="1",
        bundle_fingerprint=bundle_fingerprint,
        member_id="LocalCNFuturesContractDAY1",
    )
    assert receipt.bundle_fingerprint == bundle_fingerprint
    assert receipt.member_id == "LocalCNFuturesContractDAY1"
    assert receipt.bar_type.endswith("1-DAY-LAST-EXTERNAL")
    assert receipt.selected_count == 2
    assert receipt.session_summaries[0]["trading_day"] == "2024-01-02"
    expected_settlement = {
        "contract_uid": "CFFEX|F|T|2403",
        "trading_day": "2024-01-02",
        "event_ns": receipt.first_event_ns,
        "settlement_price": "102.94",
    }
    assert receipt.settlement_records[0] == expected_settlement
    assert load_catalog_settlement_records(
        target, contract_uid="CFFEX|F|T|2403",
    )[0] == expected_settlement
    assert not any(
        "instrument_close" in item["path"].lower()
        for item in receipt.catalog_files
    ), receipt.catalog_files
    with pytest.raises(ValueError, match="identity differs"):
        load_catalog_settlement_records(target, contract_uid="CFFEX|F|T|2406")
    catalog = ParquetDataCatalog(str(target))
    readback = catalog.query_bars(identifiers=[receipt.bar_type])
    assert [bar.ts_event for bar in readback] == [
        receipt.first_event_ns, receipt.last_event_ns,
    ]


def test_budget_failure_does_not_publish_partial_catalog(tmp_path):
    require_nautilus()
    pytest.importorskip("pyarrow")
    source = ROOT / "data_mink_product/CFFEX_F_T_2403.parquet"
    if not source.is_file():
        pytest.skip("read-only local T source unavailable")
    bars = list(islice(iter_minute_bars(source, batch_size=2), 3))
    spec = FuturesContractSpec(
        "T2403", "CFFEX", "T", Decimal("0.005"), 3, Decimal("10000"),
        "CNY", 1, 2_000_000_000_000_000_000, Decimal("0.02"),
        Decimal("0.02"), "test-only fixture", resolved_contract_minute_source(),
    )
    target = tmp_path / "catalog"
    with pytest.raises(ValueError, match="max_bars"):
        stage_contract_minute_catalog(
            source, target, contract_uid="CFFEX|F|T|2403",
            instrument_spec=spec, start_ns=bars[0].clock.interval_end_ns,
            end_ns=bars[-1].clock.interval_end_ns,
            batch_bars=1, max_bars=2,
        )
    assert not target.exists()
    assert not list(tmp_path.iterdir())
