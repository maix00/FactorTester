"""Native-engine regression for causal continuous-signal execution routes."""

from __future__ import annotations

import csv
from calendar import timegm
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from server.services.nautilus_bridge.replay.catalog_replay import (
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
from server.services.nautilus_bridge.replay.strategy import (
    run_strategy_families_replay,
)
from server.services.nautilus_bridge.strategy_families import (
    CrossSectionalGroup,
    ThresholdState,
)
from tools.data.types import DataColumn, DataColumnRef
from tools.factors.adapters.alpha.columns import CLOSE_RAW
from tools.factors.authoring import (
    ColumnRef,
    adjust_column,
)
from tests.nautilus_runtime import require_nautilus
from tests.nautilus_source_fixture import resolved_contract_minute_source
from traderesearch_data.nautilus import ContinuousAdjustmentPolicy

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _source_rows(contract_uid: str, instrument_id: str, *, count: int = 8):
    start = datetime(2024, 1, 2, 9, 31)
    rows = []
    for index in range(count):
        close_time = start + timedelta(minutes=index)
        close_ns = int(close_time.replace(tzinfo=SHANGHAI).timestamp()) * 1_000_000_000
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
    normalized = parsed.astimezone(timezone.utc)
    return timegm(normalized.utctimetuple()) * 1_000_000_000 + normalized.microsecond * 1_000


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


def _execution_plan(strategy_id: str, factor_mode: str):
    from server.services.nautilus_bridge.config import (
        compile_frozen_execution_plan,
        freeze_instrument_execution_policy,
    )

    capital = "10000000"
    return compile_frozen_execution_plan(
        {
            "factor_mode": factor_mode,
            # These eight-Bar catalogs are contract probes, not performance
            # runs. Keep the production auto-warmup requirement intact.
            "factor_warmup": {"mode": "disabled", "diagnostic_only": True},
            "data_source_ref": "local:T-TL-roll-route-fixture",
            "source_version": "sha256:" + "2" * 64,
            "product_scope_refs": ["product-group:roll-route"],
            "instrument_execution_policy": freeze_instrument_execution_policy(
                preset="basic",
            ).manifest(),
            "start_utc": "2024-01-01T00:00:00Z",
            "end_utc": "2025-01-01T00:00:00Z",
            "bar_end_timestamps": True,
            "execution_price_basis": "open",
            "execution_timing": "next_bar_open",
            "initial_capital_major": capital,
            "base_currency": "CNY",
            "account_model": "one_account_per_venue",
            "execution_model": "one_backtest_engine_per_run",
            "shared_market_data": True,
            "venues": [{
                "name": "CFFEX", "account_type": "MARGIN", "oms_type": "HEDGING",
                "starting_balances": [f"{capital} CNY"], "base_currency": "CNY",
                "native_config": {"fee_model": {"type": "zero"}},
            }],
            "strategy_venue_bindings": [{
                "strategy_id": strategy_id,
                "venue_ids": ["CFFEX"],
                "product_scope_refs": ["product-group:roll-route"],
            }],
        },
        feed_kind="bar",
        adapter_capabilities=frozenset({"native_bar_open_market_orders"}),
    )


@pytest.mark.parametrize("factor_mode", ["incremental", "precomputed"])
@pytest.mark.parametrize("family_kind", ["threshold", "buy_and_hold_group"])
def test_native_replay_closes_old_contract_before_opening_new_route(
    tmp_path, factor_mode, family_kind,
):
    require_nautilus()
    uid_old = "CFFEX|F|T|2403"
    uid_new = "CFFEX|F|T|2406"
    sources = {}
    bars = {}
    for uid, month in ((uid_old, "2403"), (uid_new, "2406")):
        path = tmp_path / f"{month}.parquet"
        pq.write_table(pa.Table.from_pylist(_source_rows(uid, f"T{month}")), path)
        sources[uid] = path
        bars[uid] = list(iter_minute_bars(path, batch_size=8))

    signal_rows = (
        _source_rows(uid_old, "T2403")[:4]
        + _source_rows(uid_new, "T2406")[4:]
    )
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
    execution_receipts = {}
    for uid, month in ((uid_old, "2403"), (uid_new, "2406")):
        target = tmp_path / f"contract-{month}"
        execution_receipts[uid] = stage_contract_minute_catalog(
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

    family = (
        ThresholdState(entry=0.0, exit=0.0, side_mode="long_only")
        if family_kind == "threshold"
        else CrossSectionalGroup(2, 2, position_policy="buy_and_hold")
    )
    result = run_strategy_families_replay(
        inputs={signal_product_ref: SignalReplayInput(signal_dir, signal_product_ref)},
        strategies=[{
            "strategy_id": "Roll-Route",
            "products": (signal_product_ref,),
            "factor_bindings": {"signal": CLOSE_RAW.rolling(2).semantics(min_periods=1).mean()},
            "factor_refs": {"signal": "factor:v2:" + "c" * 43},
            "family": family,
        }],
        output_dir=tmp_path / "reports",
        max_bars=8,
        max_total_bars=24,
        batch_minutes=2,
        execution_inputs=execution_inputs,
        execution_routes=routes,
        factor_mode=factor_mode,
        execution_plan=_execution_plan("Roll-Route", factor_mode),
        report_outputs=frozenset({"backtest_fills"}),
    )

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
    assert result["factor_mode"] == factor_mode
    assert result["bars"] == 24
    assert result["factor_precompute_passes"] == (1 if factor_mode == "precomputed" else 0)
    assert old_entry and old_close and new_entry
    route_types = {
        route["execution_instrument_id"]: route["execution_bar_type"]
        for route in result["execution_route_provenance"]
    }
    assert route_types == {
        "T2403.CFFEX": execution_receipts[uid_old].bar_type,
        "T2406.CFFEX": execution_receipts[uid_new].bar_type,
    }
    assert min(_timestamp_ns(row["ts_event"]) for row in new_entry) >= max(
        _timestamp_ns(row["ts_event"]) for row in old_close
    )


def test_bundle_adjusted_data_column_reaches_native_precompute_and_trading_engine(
    tmp_path,
):
    """An opted-in, receipt-matched Bundle column uses the same native factor path."""
    require_nautilus()
    from traderesearch_data.nautilus import ContinuousAdjustmentPolicy
    from tools.data.types import DataColumn

    uid = "CFFEX|F|T|2403"
    source = tmp_path / "bundle-source.parquet"
    pq.write_table(pa.Table.from_pylist(_source_rows(uid, "T2403")), source)
    bars = list(iter_minute_bars(source, batch_size=8))
    contract_dir = tmp_path / "bundle-contract"
    stage_contract_minute_catalog(
        source, contract_dir, contract_uid=uid,
        instrument_spec=_contract_spec("2403"),
        start_ns=bars[0].clock.interval_end_ns,
        end_ns=bars[-1].clock.interval_end_ns,
        max_bars=8, batch_bars=4,
    )

    series_ref = "Product/Futures/ContinuousSeries/_products/T.CFE::front_adjusted"
    signal_product_ref = "Local/TestBundle@1/Signal/T.CFE::front_adjusted"
    signal_dir = tmp_path / "bundle-signal"
    policy = ContinuousAdjustmentPolicy.default()
    fingerprint = "sha256:" + "a" * 64
    stage_signal_minute_catalog(
        source, signal_dir, signal_product_ref=signal_product_ref,
        series_ref=series_ref, price_basis="front_adjusted_future_dependent",
        adjustment_policy=policy, bars=iter_minute_bars(
            source, batch_size=8, continuous_product=series_ref,
        ), max_bars=8, batch_bars=4,
        bundle_id="Local", bundle_version="1", bundle_fingerprint=fingerprint,
        member_id="LocalCNFuturesMIN1", source_manager_id="manager-a",
        source_node_id="node-a", source_installation_ref="install-a",
        source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
    )
    adjustment = {"state": "adjusted", **policy.manifest()}
    reference = DataColumnRef(
        column_key="close_adjusted", factor_name_token="CA",
        value_type="float64", authority="manager-a", bundle_id="Local",
        bundle_version="1", bundle_fingerprint=fingerprint,
        member_id="LocalCNFuturesMIN1", installation_ref="install-a",
        node_id="node-a",
        product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
        series_ref=series_ref, source_column="close_price_adjusted",
        native_column="CA", adjustment=adjustment,
    )
    expression = adjust_column(
        ColumnRef(DataColumn.CLOSE), policy.manifest(),
        bundle_adjusted_data=ColumnRef(reference), reuse_source_data=True,
    ).rolling(2).semantics(min_periods=1).mean()
    routes = ({
        "product_ref": signal_product_ref,
        "execution_catalog_key": str(contract_dir),
        "effective_at_ns": bars[0].clock.interval_open_ns,
        "observed_at_ns": bars[0].clock.available_at_ns + 1,
        "mapping_ref": "fixture:T2403",
    },)

    outcomes = {}
    for factor_mode in ("incremental", "precomputed"):
        trace_path = tmp_path / f"bundle-{factor_mode}.jsonl"
        reports = tmp_path / f"bundle-{factor_mode}-reports"
        run = run_strategy_families_replay(
            inputs={signal_product_ref: SignalReplayInput(signal_dir, signal_product_ref)},
            strategies=[{
                "strategy_id": "Bundle-Adjusted-Column",
                "products": (signal_product_ref,),
                "factor_bindings": {"signal": expression},
                "factor_refs": {"signal": "factor:v2:" + "d" * 43},
                "family": ThresholdState(entry=100, exit=0, side_mode="long_only"),
            }],
            output_dir=reports, max_bars=8, max_total_bars=16, batch_minutes=2,
            execution_inputs={str(contract_dir): ReplayInput(contract_dir, uid)},
            execution_routes=routes, factor_mode=factor_mode, trace_path=trace_path,
            execution_plan=_execution_plan("Bundle-Adjusted-Column", factor_mode),
            report_outputs=frozenset({"backtest_fills"}),
        )
        with (reports / "fills.csv").open(newline="", encoding="utf-8") as stream:
            fills = [tuple(row[field] for field in (
                "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
            )) for row in csv.DictReader(stream)]
        outcomes[factor_mode] = {
            "result": run, "trace": trace_path.read_text(encoding="utf-8"),
            "fills": fills,
        }

    incremental = outcomes["incremental"]
    precomputed = outcomes["precomputed"]
    assert incremental["trace"] == precomputed["trace"]
    assert incremental["result"]["orders"] == precomputed["result"]["orders"] > 0
    assert incremental["fills"] == precomputed["fills"]
    assert incremental["result"]["factor_precompute_passes"] == 0
    assert precomputed["result"]["factor_precompute_passes"] == 1
    assert incremental["result"]["precomputed_factor_rows"] == 0
    assert precomputed["result"]["precomputed_factor_rows"] == 8
    assert precomputed["result"]["bars"] == 16
    assert precomputed["result"]["factor_precompute_replay"]["bars"] == 8
    assert all(
        item["result"]["python_factor_bar_callbacks"] == 0
        for item in outcomes.values()
    )


def test_native_precompute_keeps_same_product_bundle_columns_bound_to_their_node(
    tmp_path,
):
    """A same-named series from another node must not fill a typed factor input."""
    require_nautilus()
    uid = "CFFEX|F|T|2403"
    series_ref = (
        "Product/Futures/ContinuousSeries/_products/T.CFE::front_adjusted"
    )
    fingerprint = "sha256:" + "b" * 64
    source_inputs = {}
    source_refs = {}
    for node, installation, offset in (
        ("node-a", "install-a", 0.0),
        ("node-b", "install-b", 1000.0),
    ):
        source_rows = _source_rows(uid, "T2403")
        for row in source_rows:
            for name in ("open_price", "highest_price", "lowest_price", "close_price"):
                row[name] += offset
        source_path = tmp_path / f"{node}.parquet"
        pq.write_table(pa.Table.from_pylist(source_rows), source_path)
        product_ref = f"manager-a/Local@1/{node}/LocalCNFuturesMIN1/{series_ref}"
        catalog_dir = tmp_path / f"{node}-catalog"
        receipt = stage_signal_minute_catalog(
            source_path, catalog_dir,
            signal_product_ref=product_ref, series_ref=series_ref,
            price_basis="front_adjusted_future_dependent",
            adjustment_policy=ContinuousAdjustmentPolicy.default(),
            bars=iter_minute_bars(
                source_path, batch_size=8, continuous_product=series_ref,
            ),
            max_bars=8, batch_bars=4, bundle_id="Local", bundle_version="1",
            bundle_fingerprint=fingerprint, member_id="LocalCNFuturesMIN1",
            source_manager_id="manager-a", source_node_id=node,
            source_installation_ref=installation,
            source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
        )
        source_inputs[product_ref] = SignalReplayInput(catalog_dir, product_ref)
        source_refs[node] = receipt

    # Both installations feed Alpha. The selected strategy trades the
    # physical futures catalog bound to node-a, not its signal instrument.
    physical_source = tmp_path / "node-a.parquet"
    physical_dir = tmp_path / "physical"
    physical_receipt = stage_contract_minute_catalog(
        physical_source, physical_dir, contract_uid=uid,
        instrument_spec=_contract_spec("2403"),
        start_ns=source_refs["node-a"].first_event_ns,
        end_ns=source_refs["node-a"].last_event_ns,
        batch_bars=4, max_bars=8,
    )
    node_a_product = source_refs["node-a"].signal_product_ref
    physical_route = {
        "product_ref": node_a_product,
        "execution_catalog_key": str(physical_dir),
        "effective_at_ns": physical_receipt.first_event_ns,
        "observed_at_ns": physical_receipt.first_available_ns,
        "mapping_ref": "fixture:node-a-T2403",
    }

    reference = DataColumnRef(
        column_key="close_adjusted", factor_name_token="CA",
        value_type="float64", authority="manager-a", bundle_id="Local",
        bundle_version="1", bundle_fingerprint=fingerprint,
        member_id="LocalCNFuturesMIN1", installation_ref="install-a",
        node_id="node-a",
        product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
        series_ref=series_ref, source_column="close_price_adjusted",
        native_column="CA",
        adjustment={"state": "adjusted", **ContinuousAdjustmentPolicy.default().manifest()},
    )
    factor = ColumnRef(reference)
    outcomes = {}
    for factor_mode in ("incremental", "precomputed"):
        reports = tmp_path / f"node-bound-{factor_mode}-reports"
        trace = tmp_path / f"node-bound-{factor_mode}.jsonl"
        result = run_strategy_families_replay(
            inputs=source_inputs,
            strategies=[{
                "strategy_id": "Node-Bound-Column",
                "products": (node_a_product,),
                "factor_bindings": {"signal": factor},
                "factor_refs": {"signal": "factor:v2:" + "f" * 43},
                "family": ThresholdState(entry=0, exit=0, side_mode="long_only"),
            }],
            output_dir=reports, max_bars=8, max_total_bars=24,
            execution_inputs={str(physical_dir): ReplayInput(physical_dir, uid)},
            execution_routes=(physical_route,),
            batch_minutes=2, factor_mode=factor_mode, trace_path=trace,
            execution_plan=_execution_plan("Node-Bound-Column", factor_mode),
            report_outputs=frozenset({"backtest_fills"}),
        )
        with (reports / "fills.csv").open(newline="", encoding="utf-8") as stream:
            fills = [row["instrument_id"] for row in csv.DictReader(stream)]
        outcomes[factor_mode] = {
            "result": result, "trace": trace.read_text(encoding="utf-8"),
            "fills": fills,
        }

    incremental = outcomes["incremental"]
    precomputed = outcomes["precomputed"]
    assert incremental["trace"] == precomputed["trace"]
    assert incremental["result"]["orders"] == precomputed["result"]["orders"] > 0
    assert incremental["fills"] == precomputed["fills"]
    assert set(incremental["fills"]) == {physical_receipt.instrument_id}
    assert incremental["result"]["factor_precompute_passes"] == 0
    assert precomputed["result"]["factor_precompute_passes"] == 1
    assert precomputed["result"]["precomputed_factor_rows"] == 8
    assert precomputed["result"]["factor_precompute_replay"]["bars"] == 16
    assert all(
        item["result"]["python_factor_bar_callbacks"] == 0
        for item in outcomes.values()
    )


@pytest.mark.parametrize("direction", ["forward", "backward", "mixed"])
@pytest.mark.parametrize(
    ("numerator_column", "denominator_column", "ratio"),
    [("CLOSE", "CLOSE", 2.0), ("VWAP", "VWAP", 2.5), ("CLOSE", "VWAP", 2.5)],
)
def test_bridge_factor_modes_consume_nautilus_adjusted_continuous_bars(
    tmp_path, direction, numerator_column, denominator_column, ratio,
):
    """Direction and selected ratio columns reach Nautilus in both factor modes."""
    import json

    require_nautilus()
    uid_old = "CFFEX|F|T|2403"
    uid_new = "CFFEX|F|T|2406"
    source_paths = {}
    source_bars = {}
    for uid, month, offset in (
        (uid_old, "2403", 0.0), (uid_new, "2406", 100.0),
    ):
        path = tmp_path / f"adjustment-{month}.parquet"
        rows = _source_rows(uid, f"T{month}")
        for row in rows:
            for name in ("open_price", "highest_price", "lowest_price", "close_price"):
                row[name] += offset
        pq.write_table(pa.Table.from_pylist(rows), path)
        source_paths[uid] = path
        source_bars[uid] = list(iter_minute_bars(path, batch_size=8))

    signal_rows = _source_rows(uid_old, "T2403")[:4]
    signal_rows.extend(
        {
            **row,
            **{
                name: row[name] + 100.0
                for name in ("open_price", "highest_price", "lowest_price", "close_price")
            },
        }
        for row in _source_rows(uid_new, "T2406")[4:]
    )
    signal_path = tmp_path / "adjustment-signal.parquet"
    pq.write_table(pa.Table.from_pylist(signal_rows), signal_path)
    signal_bars = [bar for bar in iter_minute_bars(
        signal_path,
        batch_size=8,
        continuous_product="Product/Futures/ContinuousSeries/_products/T.CFE::test_roll",
    ) if isinstance(bar, MarketBar)]
    typed_custom_numerator = (
        numerator_column == denominator_column == "VWAP"
        and direction == "backward"
    )
    composite_alpha = composite_legacy = None
    composite_operator_manifests = ()
    if typed_custom_numerator:
        from alpha.factor import (
            ColumnRef as AlphaColumnRef,
            ContinuousAdjustmentOperator,
            adjust_column as alpha_adjust_column,
        )

        composite_alpha = alpha_adjust_column(
            AlphaColumnRef(DataColumn.CLOSE), ContinuousAdjustmentOperator(),
            direction="backward",
            ratio_numerator=AlphaColumnRef(DataColumn.CLOSE) * 2,
            ratio_denominator=AlphaColumnRef(DataColumn.VWAP),
        )
        composite_legacy = ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve(
            param_values={
                "ContinuousAdjustmentDirection": "backward",
                "ContinuousAdjustmentNumerator": ColumnRef(DataColumn.CLOSE) * 2,
                "ContinuousAdjustmentDenominator": ColumnRef(DataColumn.VWAP),
            },
        )
        composite_operator_manifests = (
            composite_alpha.operator.manifest(), dict(composite_legacy.policy),
        )
    numerator_selector = (
        "previous_active_contract_end_bundle:vwap_auction"
        if typed_custom_numerator
        else f"previous_active_contract_end_{numerator_column.lower()}"
    )
    selector = (
        f"{numerator_selector}|"
        f"new_contract_previous_trading_day_{denominator_column.lower()}"
    )
    close_selector = (
        "previous_active_contract_end_close|"
        "new_contract_previous_trading_day_close"
    )
    vwap_selector = (
        "previous_active_contract_end_vwap|"
        "new_contract_previous_trading_day_vwap"
    )
    close_vwap_selector = (
        "previous_active_contract_end_close|"
        "new_contract_previous_trading_day_vwap"
    )
    adjustment_inputs = {
        close_selector: (Decimal("100"), Decimal("200")),
        # Deliberately differs from GenerateMain's default close ratio.
        vwap_selector: (Decimal("100"), Decimal("250")),
        close_vwap_selector: (Decimal("100"), Decimal("250")),
        "previous_active_contract_end_bundle:vwap_auction|"
        "new_contract_previous_trading_day_vwap": (
            Decimal("100"), Decimal("250"),
        ),
    }
    for operator in composite_operator_manifests:
        adjustment_inputs[
            f"{operator['ratio_numerator']}|{operator['ratio_denominator']}"
        ] = (Decimal("200"), Decimal("250"))
    signal_product_ref = "Local/TestBundle@1/Signal/T.CFE::test_roll"
    ratio_overrides = {signal_product_ref: {
        (uid_new, signal_bars[4].clock.interval_open_ns, key): pair
        for key, pair in adjustment_inputs.items()
    }}
    signal_dir = tmp_path / "adjustment-signal-catalog"
    staged_signal = stage_signal_minute_catalog(
        signal_path, signal_dir,
        signal_product_ref=signal_product_ref,
        series_ref="Product/Futures/ContinuousSeries/_products/T.CFE::test_roll",
        price_basis="raw",
        adjustment_policy=ContinuousAdjustmentPolicy.raw(),
        bundle_id="Local", bundle_version="1",
        bundle_fingerprint="sha256:" + "c" * 64,
        member_id="LocalCNFuturesMIN1", source_manager_id="manager-a",
        source_node_id="node-a", source_installation_ref="install-a",
        source_product_ref="Product/Futures/CNFutures/_products/T.CFE",
        bars=iter(signal_bars), max_bars=8, batch_bars=4,
    )

    execution_inputs = {}
    for uid, month in ((uid_old, "2403"), (uid_new, "2406")):
        target = tmp_path / f"adjustment-contract-{month}"
        stage_contract_minute_catalog(
            source_paths[uid], target, contract_uid=uid,
            instrument_spec=_contract_spec(month),
            start_ns=source_bars[uid][0].clock.interval_end_ns,
            end_ns=source_bars[uid][-1].clock.interval_end_ns,
            batch_bars=4, max_bars=8,
        )
        execution_inputs[str(target)] = ReplayInput(target, uid)

    receipt_path = signal_dir / "factor_tester_signal_catalog_receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    new_route = next(
        item for item in receipt["route_observations"]
        if item["contract_uid"] == uid_new
    )
    assert new_route["trading_day"] == next(
        bar.trading_day.isoformat() for bar in signal_bars if bar.contract_uid == uid_new
    )
    assert new_route["pre_contract_uid"] == uid_old
    assert new_route["post_contract_uid"] == uid_new
    assert new_route["pre_instrument_id"] == "T2403.CFFEX"
    assert new_route["post_instrument_id"] == "T2406.CFFEX"
    assert "adjustment_inputs" not in new_route
    receipt_path.write_text(
        json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )

    numerator = ColumnRef(DataColumn[numerator_column])
    if (numerator_column, denominator_column, direction) == ("VWAP", "VWAP", "backward"):
        numerator = ColumnRef(DataColumnRef(
            # The Bundle's auction VWAP is a distinct data column even though
            # its Nautilus Bar adapter projects the numeric input through VWAP.
            column_key="vwap_auction", factor_name_token="VW", value_type="float64",
            authority="manager-a", bundle_id="Local", bundle_version="1",
            bundle_fingerprint="sha256:" + "c" * 64,
            member_id="LocalCNFuturesMIN1", installation_ref="install-a",
            node_id="node-a",
            product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
            series_ref="Product/Futures/ContinuousSeries/_products/T.CFE::test_roll",
            source_column="VWAP", native_column="VWAP",
            adjustment={
                "state": "raw", "method": "none", "direction": "none",
                "price_basis": "raw_close", "anchor": "none",
            },
        ))
    denominator = ColumnRef(DataColumn[denominator_column])

    def adjusted(direction_value):
        return ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve(param_values={
            "ContinuousAdjustmentDirection": direction_value,
            "ContinuousAdjustmentNumerator": numerator,
            "ContinuousAdjustmentDenominator": denominator,
        })

    if direction == "mixed":
        adjusted_close = CLOSE_RAW + adjusted("forward") + adjusted("backward")
    else:
        adjusted_close = adjusted(direction)

    expressions = {"legacy": adjusted_close}
    if typed_custom_numerator:
        expressions["alpha"] = alpha_adjust_column(
            AlphaColumnRef(DataColumn.CLOSE), ContinuousAdjustmentOperator(),
            direction="backward",
            ratio_numerator=AlphaColumnRef(numerator.column),
            ratio_denominator=AlphaColumnRef(DataColumn.VWAP),
        )
        expressions["legacy-composite"] = composite_legacy
        expressions["alpha-composite"] = composite_alpha

    routes = (
        {
            "product_ref": signal_product_ref,
            "execution_catalog_key": str(tmp_path / "adjustment-contract-2403"),
            "effective_at_ns": signal_bars[0].clock.interval_open_ns,
            "observed_at_ns": signal_bars[0].clock.interval_end_ns,
            "mapping_ref": "fixture:T2403",
        },
        {
            "product_ref": signal_product_ref,
            "execution_catalog_key": str(tmp_path / "adjustment-contract-2406"),
            "effective_at_ns": signal_bars[4].clock.interval_open_ns,
            "observed_at_ns": signal_bars[4].clock.available_at_ns + 1,
            "mapping_ref": "fixture:T2406",
        },
    )
    outcomes = {}
    for graph_name, expression in expressions.items():
        for factor_mode in ("incremental", "precomputed"):
            trace_path = tmp_path / f"adjusted-{graph_name}-{factor_mode}.jsonl"
            report_dir = tmp_path / f"adjusted-{graph_name}-{factor_mode}-reports"
            result = run_strategy_families_replay(
                inputs={signal_product_ref: SignalReplayInput(signal_dir, signal_product_ref)},
                strategies=[{
                    "strategy_id": "Adjusted-Signal",
                    "products": (signal_product_ref,),
                    "factor_bindings": {"signal": expression},
                    "factor_refs": {"signal": "factor:v2:" + "e" * 43},
                    "family": ThresholdState(entry=0, exit=0, side_mode="long_only"),
                }],
                output_dir=report_dir,
                max_bars=8, max_total_bars=24, batch_minutes=2,
                execution_inputs=execution_inputs, execution_routes=routes,
                factor_mode=factor_mode, trace_path=trace_path,
                adjustment_ratio_overrides=ratio_overrides,
                execution_plan=_execution_plan("Adjusted-Signal", factor_mode),
                report_outputs=frozenset({"backtest_fills"}),
            )
            trace = trace_path.read_text(encoding="utf-8")
            rows = [json.loads(line) for line in trace.splitlines()]
            with (report_dir / "fills.csv").open(
                newline="", encoding="utf-8",
            ) as stream:
                fill_rows = list(csv.DictReader(stream))
            outcomes[(graph_name, factor_mode)] = {
                "result": result,
                "trace": trace,
                "values": [value for row in rows for value in row.get("values", ())],
                "fills": [tuple(row[field] for field in (
                    "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
                )) for row in fill_rows],
            }

    incremental = outcomes[("legacy", "incremental")]
    precomputed = outcomes[("legacy", "precomputed")]
    for graph_name in expressions:
        assert outcomes[(graph_name, "incremental")]["trace"] == outcomes[(graph_name, "precomputed")]["trace"]
        assert outcomes[(graph_name, "incremental")]["fills"] == outcomes[(graph_name, "precomputed")]["fills"]
    if "alpha" in expressions:
        for factor_mode in ("incremental", "precomputed"):
            assert outcomes[("alpha", factor_mode)]["trace"] == outcomes[("legacy", factor_mode)]["trace"]
            assert outcomes[("alpha", factor_mode)]["fills"] == outcomes[("legacy", factor_mode)]["fills"]
            assert outcomes[("alpha-composite", factor_mode)]["trace"] == outcomes[("legacy-composite", factor_mode)]["trace"]
            assert outcomes[("alpha-composite", factor_mode)]["fills"] == outcomes[("legacy-composite", factor_mode)]["fills"]
    assert incremental["result"]["bars"] == precomputed["result"]["bars"] == 24
    assert incremental["result"]["factor_precompute_passes"] == 0
    assert precomputed["result"]["factor_precompute_passes"] == 1
    assert incremental["result"]["precomputed_factor_rows"] == 0
    assert precomputed["result"]["precomputed_factor_rows"] == 8
    assert precomputed["result"]["factor_precompute_replay"]["bars"] == 24
    assert precomputed["result"]["trading_replay_passes"] == 1
    assert precomputed["result"]["python_factor_bar_callbacks"] == 0
    assert incremental["trace"] == precomputed["trace"]
    assert incremental["result"]["orders"] == precomputed["result"]["orders"]
    assert incremental["result"]["orders"] > 0
    assert incremental["fills"] == precomputed["fills"]
    values = incremental["values"]
    assert len(values) == 8
    if direction == "forward":
        expected = [ratio * (103.0 + index / 10) for index in range(4)] + [
            203.4 + index / 10 for index in range(4)
        ]
    elif direction == "backward":
        expected = [103.0 + index / 10 for index in range(4)] + [
            (203.4 + index / 10) / ratio for index in range(4)
        ]
    else:
        expected = [(2.0 + ratio) * (103.0 + index / 10) for index in range(4)] + [
            (2.0 + 1.0 / ratio) * (203.4 + index / 10) for index in range(4)
        ]
    assert values == pytest.approx(expected)


def test_native_contract_expiry_closes_an_open_futures_position():
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import InstrumentClose, InstrumentCloseType, Price

    from server.services.nautilus_bridge.market_data import to_nautilus_instrument
    from tests.server.test_nautilus_bridge_historical_rule_events import (
        _Probe,
        _bars,
        _engine,
    )

    require_nautilus()
    first_bar_ns = 1_704_159_060_000_000_000
    close_event_ns = first_bar_ns + 3 * 60_000_000_000 - 1
    expiration_ns = close_event_ns + 1
    instrument = to_nautilus_instrument(FuturesContractSpec(
        instrument_code="T2403", venue="CFFEX", underlying="T",
        price_increment=Decimal("0.005"), price_precision=3,
        multiplier=Decimal("10000"), currency="CNY",
        activation_ns=1, expiration_ns=expiration_ns,
        margin_init=Decimal("0.02"), margin_maint=Decimal("0.02"),
        provenance="synthetic expiry regression fixture",
        resolved_source=resolved_contract_minute_source(),
    ))
    engine = _engine(instrument, MakerTakerFeeModel(
        maker_rate=Decimal("0"), taker_rate=Decimal("0"),
    ))
    probe = _Probe.make(instrument, buy_at=1)
    engine.add_strategy(probe)
    try:
        bars = _bars(instrument, count=3)
        close = InstrumentClose(
            instrument.id,
            Price.from_str("103.000"),
            InstrumentCloseType.CONTRACT_EXPIRED,
            close_event_ns,
            expiration_ns,
        )
        engine.add_data([*bars, close])
        engine.run()
        engine.end()

        expiry_fills = [
            event for event in probe.fills
            if str(event.order_side).upper().endswith("SELL")
        ]
        assert expiry_fills
        assert str(expiry_fills[-1].last_px) == "103.000"
        assert not engine.cache.positions_open(
            None, instrument.id, None, None, None,
        )
    finally:
        engine.dispose()


@pytest.mark.parametrize("factor_mode", ["precomputed", "incremental"])
def test_two_sources_share_one_identical_physical_tape(tmp_path, factor_mode):
    import json
    import shutil

    from itertools import islice

    from traderesearch_data.nautilus import CatalogMemberRef, CatalogSet

    from tests.server.strategy_replay_support import sizing_execution_plan
    from tests.nautilus_catalog_fixture import LOCAL_CNFUTURES_ROOT, stage_real_contract_catalog

    require_nautilus()
    physical = stage_real_contract_catalog(tmp_path, count=8)
    second_dir = tmp_path / "other-installation"
    shutil.copytree(physical.catalog_dir, second_dir)
    source = LOCAL_CNFUTURES_ROOT / "data_mink_product/CFFEX_F_T_2403.parquet"
    bars = list(islice(iter_minute_bars(source, batch_size=8), 8))
    inputs, routes, strategies, execution_inputs = {}, [], [], {}
    physical_refs = []
    for index, physical_dir in enumerate((physical.catalog_dir, second_dir)):
        signal_ref = f"node-{index}/T"
        signal_path = tmp_path / f"signal-{index}"
        stage_signal_minute_catalog(
            source, signal_path, signal_product_ref=signal_ref,
            series_ref=signal_ref, price_basis="raw",
            adjustment_policy=ContinuousAdjustmentPolicy.raw(),
            bars=islice(iter_minute_bars(
                source, batch_size=8, continuous_product=signal_ref,
            ), 8),
            max_bars=8,
        )
        inputs[signal_ref] = SignalReplayInput(signal_path, signal_ref)
        physical_receipt_path = physical_dir / "factor_tester_catalog_receipt.json"
        physical_receipt = json.loads(physical_receipt_path.read_text())
        source_identity = {
            "bundle_id": "Local", "member_id": "ContractsMIN1",
            "source_manager_id": "manager", "source_node_id": f"node-{index}",
            "source_installation_ref": f"installation-{index}",
        }
        physical_receipt_path.write_text(json.dumps({**physical_receipt, **source_identity}))
        frozen_ref = CatalogMemberRef(
            authority="Local", product_ref=signal_ref, source_product_ref="T.CFE",
            contract_uid=physical.expected_contract_uid, catalog_dir=physical_dir,
            bar_type=physical_receipt["bar_type"], source_revision=physical_receipt["source_sha256"],
            **source_identity,
        )
        physical_refs.append(frozen_ref)
        execution_inputs[str(physical_dir)] = ReplayInput(
            physical_dir, physical.expected_contract_uid, frozen_ref=frozen_ref,
        )
        routes.append({
            "product_ref": signal_ref, "execution_catalog_key": str(physical_dir),
            "effective_at_ns": bars[0].clock.interval_open_ns,
            "observed_at_ns": bars[0].clock.available_at_ns + 1,
            "mapping_ref": f"mapping-{index}",
            "identity": {"execution_node_id": frozen_ref.source_node_id},
        })
        strategies.append({
            "strategy_id": f"Threshold-{index}", "products": [signal_ref],
            "factor_bindings": {"signal": CLOSE_RAW},
            "factor_refs": {"signal": "factor:v2:" + "a" * 43},
            "family": ThresholdState(entry=1, exit=0, side_mode="long_only"),
        })
    assert CatalogSet(tuple(physical_refs)).refs == tuple(physical_refs)
    plan = sizing_execution_plan(
        10_000_000, ("Threshold-0", "Threshold-1"), factor_mode=factor_mode,
    )
    options = dict(
        inputs=inputs, strategies=strategies, output_dir=tmp_path / "reports",
        execution_inputs=execution_inputs, execution_routes=routes,
        execution_plan=plan, max_total_bars=24, report_outputs=frozenset({"backtest_fills"}),
    )
    result = run_strategy_families_replay(**options)
    assert result["bars"] == 24
    assert result["orders"] >= 2
    assert {row["execution_node_id"] for row in result["execution_route_provenance"]} == {
        "node-0", "node-1",
    }

    receipt_path = second_dir / "factor_tester_catalog_receipt.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["selected_bars_sha256"] = "0" * 64
    receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="different tapes"):
        run_strategy_families_replay(**options)
