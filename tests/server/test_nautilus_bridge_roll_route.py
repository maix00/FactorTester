"""Native-engine regression for causal continuous-signal execution routes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq

from server.services.nautilus_bridge.backtest_runner import (
    ReplayInput,
    SignalReplayInput,
)
from server.services.nautilus_bridge.catalog import (
    stage_contract_minute_catalog,
    stage_signal_minute_catalog,
)
from server.services.nautilus_bridge.market_data import (
    FuturesContractSpec,
    MarketBar,
    iter_minute_bars,
)
from server.services.nautilus_bridge.strategy_backtest import (
    run_strategy_families_replay,
)
from server.services.nautilus_bridge.strategy_families import ThresholdState
from tools.factors.expr import CLOSE
from tests.nautilus_runtime import require_nautilus
from tests.nautilus_source_fixture import resolved_contract_minute_source
from traderesearch_data.nautilus import ContinuousAdjustmentPolicy


def _source_rows(contract_uid: str, instrument_id: str, *, count: int = 8):
    timezone = ZoneInfo("Asia/Shanghai")
    start = datetime(2024, 1, 2, 9, 31)
    rows = []
    for index in range(count):
        close_time = start + timedelta(minutes=index)
        close_ns = int(close_time.replace(tzinfo=ZoneInfo("Asia/Shanghai")).timestamp()) * 1_000_000_000
        close = 103.0 + index / 10
        rows.append({
            "trade_time": close_time,
            "trade_timestamp": close_ns,
            "trading_day": datetime(2024, 1, 2),
            "contract_uid": contract_uid,
            "instrument_id": instrument_id,
            "open_price": close,
            "highest_price": close,
            "lowest_price": close,
            "close_price": close,
            "volume": 100.0,
            "open_interest": 1000.0,
        })
    return rows


def _timestamp_ns(value: str) -> int:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp() * 1_000_000_000)


def _contract_spec(month: str) -> FuturesContractSpec:
    return FuturesContractSpec(
        instrument_code=f"T{month}", venue="CFFEX", underlying="T",
        price_increment=Decimal("0.005"), price_precision=3,
        multiplier=Decimal("10000"), currency="CNY",
        activation_ns=1, expiration_ns=2_000_000_000_000_000_000,
        margin_init=Decimal("0.02"), margin_maint=Decimal("0.02"),
        provenance="synthetic route regression fixture",
        resolved_source=resolved_contract_minute_source(),
    )


def test_native_replay_closes_old_contract_before_opening_new_route(tmp_path):
    require_nautilus()
    uid_old = "CFFEX|F|T|2403"
    uid_new = "CFFEX|F|T|2406"
    sources = {}
    bars = {}
    for uid, month in ((uid_old, "2403"), (uid_new, "2406")):
        path = tmp_path / f"{month}.parquet"
        pq.write_table(pa.Table.from_pylist(
            _source_rows(uid, f"T{month}"),
        ), path)
        sources[uid] = path
        bars[uid] = list(iter_minute_bars(path, batch_size=8))

    signal_uid_by_bar = [uid_old] * 4 + [uid_new] * 4
    signal_rows = []
    for index, uid in enumerate(signal_uid_by_bar):
        row = _source_rows(uid, f"T{uid.rsplit('|', 1)[-1]}", count=8)[index]
        signal_rows.append(row)
    signal_source = tmp_path / "continuous.parquet"
    pq.write_table(pa.Table.from_pylist(signal_rows), signal_source)
    signal_bars = list(iter_minute_bars(
        signal_source,
        batch_size=8,
        continuous_product="Product/Futures/ContinuousSeries/_products/T.CFE::test_roll",
    ))
    signal_bars = [bar for bar in signal_bars if isinstance(bar, MarketBar)]
    signal_product_ref = "Local/TestBundle@1/Signal/T.CFE::test_roll"
    signal_series_ref = "Product/Futures/ContinuousSeries/_products/T.CFE::test_roll"
    signal_dir = tmp_path / "signal-catalog"
    stage_signal_minute_catalog(
        signal_source,
        signal_dir,
        signal_product_ref=signal_product_ref,
        series_ref=signal_series_ref,
        price_basis="raw",
        adjustment_policy=ContinuousAdjustmentPolicy.raw(),
        bars=iter(signal_bars),
        max_bars=8,
        batch_bars=4,
    )

    execution_inputs = {}
    for uid, month in ((uid_old, "2403"), (uid_new, "2406")):
        target = tmp_path / f"contract-{month}"
        stage_contract_minute_catalog(
            sources[uid],
            target,
            contract_uid=uid,
            instrument_spec=_contract_spec(month),
            start_ns=bars[uid][0].clock.interval_end_ns,
            end_ns=bars[uid][-1].clock.interval_end_ns,
            batch_bars=4,
            max_bars=8,
        )
        execution_inputs[str(target)] = ReplayInput(target, uid)

    roll_bar = signal_bars[4]
    roll_observed_at_ns = roll_bar.clock.available_at_ns + 1
    routes = (
        {
            "product_ref": signal_product_ref,
            "execution_catalog_key": str(tmp_path / "contract-2403"),
            "effective_at_ns": signal_bars[0].clock.interval_open_ns,
            "observed_at_ns": signal_bars[0].clock.available_at_ns + 1,
            "mapping_ref": "fixture:T2403",
        },
        {
            "product_ref": signal_product_ref,
            "execution_catalog_key": str(tmp_path / "contract-2406"),
            "effective_at_ns": roll_bar.clock.interval_open_ns,
            "observed_at_ns": roll_observed_at_ns,
            "mapping_ref": "fixture:T2406",
        },
    )

    result = run_strategy_families_replay(
        inputs={signal_product_ref: SignalReplayInput(signal_dir, signal_product_ref)},
        strategies=[{
            "strategy_id": "Roll-Route",
            "products": (signal_product_ref,),
            "factor_bindings": {"signal": CLOSE.rolling(2).semantics(min_periods=1).mean()},
            "factor_refs": {"signal": "factor:v2:" + "c" * 43},
            "family": ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
        }],
        output_dir=tmp_path / "reports",
        max_bars=8,
        max_total_bars=24,
        batch_minutes=2,
        execution_inputs=execution_inputs,
        execution_routes=routes,
    )

    import csv

    with (tmp_path / "reports" / "fills.csv").open(
        newline="", encoding="utf-8",
    ) as stream:
        fills = list(csv.DictReader(stream))
    old_entry = [
        row for row in fills
        if row["instrument_id"] == "T2403.CFFEX" and row["order_side"] == "BUY"
        and _timestamp_ns(row["ts_event"]) < roll_observed_at_ns
    ]
    old_close = [
        row for row in fills
        if row["instrument_id"] == "T2403.CFFEX" and row["order_side"] == "SELL"
        and _timestamp_ns(row["ts_event"]) >= roll_observed_at_ns
    ]
    new_entry = [
        row for row in fills
        if row["instrument_id"] == "T2406.CFFEX" and row["order_side"] == "BUY"
        and _timestamp_ns(row["ts_event"]) >= roll_observed_at_ns
    ]
    assert result["execution_route_count"] == 2
    assert old_entry and old_close and new_entry
    assert min(_timestamp_ns(row["ts_event"]) for row in new_entry) >= max(
        _timestamp_ns(row["ts_event"]) for row in old_close
    )
