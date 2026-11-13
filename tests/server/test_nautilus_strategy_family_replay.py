from __future__ import annotations

from decimal import Decimal, ROUND_FLOOR
import json

import pytest
from alpha.factor import (
    ColumnRef as AlphaColumnRef,
    ContinuousAdjustmentOperator,
    SignalAlign,
    adjust_column,
    bar_since,
    scope_bars,
    term_spread as alpha_term_spread,
)

from tests.nautilus_runtime import require_nautilus
from tests.server.test_nautilus_catalog_replay import ROOT, _real_catalog
from tests.server.strategy_replay_support import (
    run_strategy_family_replay,
    sizing_execution_plan as _sizing_execution_plan,
)
from tests.server.strategy_policy_oracles import (
    assert_threshold_orders_follow_oracle,
    threshold_quantile_target_oracle,
)
from server.services.nautilus_bridge.replay.factor_planning import (
    _native_signal_bar_inputs,
)
from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup, ThresholdState
from tools.data.types import DataColumn, DataColumnRef

CLOSE_RAW = AlphaColumnRef(DataColumn.CLOSE)
OPEN_RAW = AlphaColumnRef(DataColumn.OPEN)
CLOSE = adjust_column(
    CLOSE_RAW, ContinuousAdjustmentOperator(), direction="forward",
    ratio_numerator=CLOSE_RAW, ratio_denominator=CLOSE_RAW,
)


def _floor_to_lot(quantity: Decimal, lot_size: Decimal) -> Decimal:
    """Independent exact oracle for the default Rust strategy policy."""
    if lot_size <= 0:
        return quantity
    sign = Decimal(-1) if quantity < 0 else Decimal(1)
    lots = (abs(quantity) / lot_size + Decimal("1e-12")).to_integral_value(
        rounding=ROUND_FLOOR,
    )
    return sign * lots * lot_size


def _semantic_fills(path):
    """Read fill outputs without per-run UUID event correlation IDs."""
    import csv

    with path.open(newline="", encoding="utf-8") as stream:
        return [
            {key: value for key, value in row.items() if key != "event_id"}
            for row in csv.DictReader(stream)
        ]


def test_retired_long_short_spread_policy_name_is_rejected():
    with pytest.raises(ValueError, match="invalid side_mode"):
        ThresholdState(1, 0, side_mode="long_short_spread")


def test_group_screen_parameters_survive_formal_execution_plan_freezing():
    from server.jobs.planning.research_execution import _strategy_execution_block

    block = _strategy_execution_block(
        {
            "strategy_specs": [{
                "template_kind": "cross_sectional_group",
                "parameters": {
                    "split_count": 4,
                    "group_index": 2,
                    "screen_rule": "between",
                    "screen_lower": -0.5,
                    "screen_upper": 1.25,
                    "position_policy": "incremental_buy_and_hold_fixed_leverage",
                    "rebalance_trigger": "membership_change",
                    "allocation_policy": "equal_notional",
                    "sizing_transform": "inverse",
                    "quantity_rounding_policy": "floor_to_lot",
                    "volatility_lookback": 32,
                    "volatility_warmup": "error",
                },
                "factor_roles": {
                    "signal": {"ref": "factor:v2:" + "a" * 43},
                    "ranking": {"ref": "factor:v2:" + "c" * 43},
                    "screen": {"ref": "factor:v2:" + "b" * 43},
                    "sizing": {"ref": "factor:v2:" + "d" * 43},
                },
            }],
        },
        {},
    )

    assert block["parameters"] == {
        "split_count": 4,
        "group_index": 2,
        "screen_rule": "between",
        "screen_lower": -0.5,
        "screen_upper": 1.25,
        "position_policy": "incremental_buy_and_hold_fixed_leverage",
        "rebalance_trigger": "membership_change",
        "allocation_policy": "equal_notional",
        "sizing_transform": "inverse",
        "quantity_rounding_policy": "floor_to_lot",
        "volatility_lookback": 32,
        "volatility_warmup": "error",
    }
    assert set(block["factor_roles"]) == {"signal", "ranking", "screen", "sizing"}


def test_inverse_volatility_hidden_factor_is_included_in_catalog_warmup():
    from alpha.factor import ColumnRef, FactorExpr
    from server.services.nautilus_bridge.replay.family_policy import (
        _family_factor_expressions,
    )
    from server.services.nautilus_bridge.warmup import (
        derive_catalog_history_requirement,
    )
    from tools.data.types import DataColumn, DataFreq

    family = CrossSectionalGroup(
        2, 1, allocation_policy="inverse_volatility", volatility_lookback=3,
    )
    expressions = _family_factor_expressions([{
        "family": family,
        "factor_bindings": {"signal": ColumnRef(DataColumn.CLOSE)},
    }])

    assert len(expressions) == 2
    assert all(isinstance(expression, FactorExpr) for expression in expressions)
    assert expressions[0].semantic_fingerprint() != expressions[1].semantic_fingerprint()
    requirement = derive_catalog_history_requirement(
        expressions,
        source_freq=DataFreq.MIN1,
        products=("T", "TL"),
        factor_mode="precomputed",
    )
    assert requirement["combined"]["source_bars"] >= 3


def test_native_signal_bar_inputs_preserve_bundle_continuous_future_params():
    receipt = {
        "instrument_id": "SIGABC.CFFEX",
        "bar_type": "SIGABC.CFFEX-1-MINUTE-LAST-EXTERNAL",
        "continuous_future_bar_type": (
            "SIGABC.CFFEX-1-MINUTE-LAST-INTERNAL@1-MINUTE-EXTERNAL"
        ),
        "continuous_future_subscription_params": {
            "continuous_future_adjustment_mode": "BACKWARD_RATIO",
            "continuous_future_transitions": [{
                "transition_time_ns": 10,
                "pre_instrument_id": "T2403.CFFEX",
                "post_instrument_id": "T2406.CFFEX",
                "pre_price": "100.0",
                "post_price": "101.0",
            }],
        },
    }
    plan = {"columns": ["CLOSE"], "column_streams": [-1]}
    bar_types, encoded_params, input_streams, additions = _native_signal_bar_inputs({
        "series:T": (None, None, receipt, None),
    }, plan, {}, ())

    assert bar_types == [receipt["continuous_future_bar_type"]]
    assert json.loads(encoded_params) == [receipt["continuous_future_subscription_params"]]
    assert json.loads(input_streams) == {"stream_count": 1, "field_streams": [0]}
    assert additions == []


def test_native_signal_bar_inputs_require_adjustment_target_identity():
    receipt = {
        "instrument_id": "SIGABC.CFFEX",
        "bar_type": "SIGABC.CFFEX-1-MINUTE-LAST-EXTERNAL",
        "continuous_future_subscription_params": {
            "continuous_future_transitions": [],
        },
    }
    with pytest.raises(ValueError, match="require a frozen continuous_future_bar_type"):
        _native_signal_bar_inputs(
            {"series:T": (None, None, receipt, None)},
            {"columns": ["CLOSE"], "column_streams": [-1]}, {}, (),
        )


def test_native_signal_bar_inputs_bind_typed_columns_to_the_receipt_node():
    reference = DataColumnRef(
        column_key="close_adjusted", factor_name_token="CA",
        value_type="float64", authority="manager-a", bundle_id="Local",
        bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesMIN1", installation_ref="install-a",
        node_id="node-a",
        product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
        series_ref=("product:Product/Futures/ContinuousSeries/_products/T.CFE::"
                    "front_adjusted"), source_column="close_price_adjusted",
        native_column="CA", adjustment={"state": "adjusted", "method": "ratio"},
    )
    receipt = {
        "instrument_id": "SIGABC.CFFEX",
        "bar_type": "SIGABC.CFFEX-1-MINUTE-LAST-EXTERNAL",
        "bundle_id": "Local", "bundle_version": "1",
        "bundle_fingerprint": "sha256:" + "a" * 64,
        "member_id": "LocalCNFuturesMIN1",
        "source_manager_id": "manager-a", "source_node_id": "node-a",
        "source_installation_ref": "install-a",
        "series_ref": reference.series_ref.removeprefix("product:"),
    }
    other_node = {**receipt, "source_node_id": "node-b"}

    _bar_types, _params, stream_map, _additions = _native_signal_bar_inputs(
        {
            "series:T": (None, None, receipt, None),
            "series:TL": (None, None, other_node, None),
        },
        {
            "columns": ["CLOSE", "CA"],
            "column_refs": [None, reference.manifest()],
            "column_streams": [-1, -1],
        },
        {}, (),
    )

    assert json.loads(stream_map) == {
        "stream_count": 1,
        "field_streams": [0, 0, 0, 1],
    }
    mismatched_product = DataColumnRef.from_value({
        **reference.manifest(),
        "product_ref": "Product/Futures/ContinuousSeries/_products/TL.CFE",
    })
    with pytest.raises(ValueError, match="no matching signal input identity"):
        _native_signal_bar_inputs(
            {"series:T": (None, None, receipt, None)},
            {
                "columns": ["CA"],
                "column_refs": [mismatched_product.manifest()],
                "column_streams": [-1],
            },
            {}, (),
        )


def test_native_adjustment_ratio_ref_can_be_bound_to_another_node():
    require_nautilus()
    reference = DataColumnRef(
        column_key="vwap", factor_name_token="VW", value_type="float64",
        authority="manager-a", bundle_id="Local", bundle_version="1",
        bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesMIN1", installation_ref="install-b",
        node_id="node-b",
        product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
        series_ref="Product/Futures/ContinuousSeries/_products/T.CFE::raw",
        source_column="VWAP", native_column="VWAP",
        adjustment={
            "state": "raw", "method": "none", "direction": "none",
            "price_basis": "raw_close", "anchor": "none",
        },
    )
    receipt = {
        "instrument_id": "SIGABC.CFFEX",
        "bar_type": "SIGABC.CFFEX-1-MINUTE-LAST-EXTERNAL",
        "bundle_id": "Local", "bundle_version": "1",
        "bundle_fingerprint": "sha256:" + "a" * 64,
        "member_id": "LocalCNFuturesMIN1",
        "source_manager_id": "manager-a", "source_node_id": "node-a",
        "source_installation_ref": "install-a",
        "series_ref": reference.series_ref,
    }
    operator = {
        "schema_version": 1, "method": "ratio", "direction": "forward",
        "price_basis": "previous_trading_day_vwap", "anchor": "latest_contract",
        "ratio_numerator": "previous_active_contract_end_vwap",
        "ratio_denominator": "new_contract_previous_trading_day_vwap",
        "ratio_numerator_source_ref": json.dumps(reference.manifest()),
    }

    # Ratio refs are read through their own frozen source bindings. The signal
    # Bar receipt can belong to another Bundle/node; only factor Bar columns
    # remain tied to this receipt's stream identity.
    with pytest.raises(ValueError, match="source receipt has no initial contract route"):
        _native_signal_bar_inputs(
            {reference.product_ref: (None, None, receipt, None)},
            {
                "columns": ["CLOSE"], "column_streams": [-1],
                "adjustment_operators": [operator],
            },
            {}, (),
            adjustment_ratio_overrides={reference.product_ref: {}},
        )


def test_formal_adjustment_staging_extracts_exact_alpha_bundle_columns():
    from alpha.factor import (
        ColumnRef as AlphaColumnRef,
        ContinuousAdjustmentOperator,
        adjust_column as alpha_adjust_column,
    )
    from server.services.nautilus_bridge.replay.factor_planning import (
        _required_adjustment_data_columns, _required_adjustment_input_plans,
    )
    from tools.data.types import DataColumn

    reference = DataColumnRef(
        column_key="vwap_auction", factor_name_token="VWAP_AUCTION",
        value_type="float64", authority="manager-a", bundle_id="Local",
        bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesMIN1", installation_ref="install-a",
        node_id="node-a",
        product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
        series_ref=(
            "Product/Futures/ContinuousSeries/_products/T.CFE::primary_raw"
        ),
        source_column="auction_vwap", native_column="VWAP",
        adjustment={"state": "raw", "method": "none", "direction": "none",
                    "price_basis": "raw", "anchor": "none"},
    )
    expression = alpha_adjust_column(
        AlphaColumnRef(DataColumn.CLOSE), ContinuousAdjustmentOperator(),
        direction="backward", ratio_numerator=AlphaColumnRef(reference) * 2,
        ratio_denominator=AlphaColumnRef(DataColumn.VWAP),
    )

    plans = _required_adjustment_input_plans(
        (expression,), products=(reference.series_ref,), factor_mode="precomputed",
    )
    assert len(plans) == 1
    assert plans[0]["role"] == "ratio_numerator"
    assert plans[0]["plan"]["column_refs"] == [reference.manifest()]
    assert _required_adjustment_data_columns(
        (expression,), adjustment_input_plans=plans,
    ) == (reference.manifest(),)


def test_native_signal_bar_inputs_do_not_alias_same_variant_from_another_product():
    reference = DataColumnRef(
        column_key="close_adjusted", factor_name_token="CA",
        value_type="float64", authority="manager-a", bundle_id="Local",
        bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesMIN1", installation_ref="install-a",
        node_id="node-a",
        product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
        series_ref=("product:Product/Futures/ContinuousSeries/_products/T.CFE::"
                    "front_adjusted"), source_column="close_price_adjusted",
        native_column="CA", adjustment={"state": "adjusted", "method": "ratio"},
    )
    receipt = {
        "instrument_id": "SIGABC.CFFEX",
        "bar_type": "SIGABC.CFFEX-1-MINUTE-LAST-EXTERNAL",
        "bundle_id": "Local", "bundle_version": "1",
        "bundle_fingerprint": "sha256:" + "a" * 64,
        "member_id": "LocalCNFuturesMIN1",
        "source_manager_id": "manager-a", "source_node_id": "node-a",
        "source_installation_ref": "install-a",
        "source_product_ref": "Product/Futures/CNFutures/_products/T.CFE",
        "series_ref": reference.series_ref,
    }
    other_product = {
        **receipt,
        "instrument_id": "SIGDEF.CFFEX",
        "bar_type": "SIGDEF.CFFEX-1-MINUTE-LAST-EXTERNAL",
        "source_product_ref": "Product/Futures/CNFutures/_products/TL.CFE",
        "series_ref": reference.series_ref.replace("T.CFE", "TL.CFE"),
    }

    _bar_types, _params, stream_map, _additions = _native_signal_bar_inputs(
        {
            "T": (None, None, receipt, None),
            "TL": (None, None, other_product, None),
        },
        {
            "columns": ["CA"],
            "column_refs": [reference.manifest()],
            "column_streams": [-1],
        },
        {}, (),
    )

    assert json.loads(stream_map) == {
        "stream_count": 1,
        "field_streams": [0, 1],
    }


def test_native_signal_bar_inputs_isolates_multiple_adjustment_streams():
    require_nautilus()
    from nautilus_trader.model import BarType
    from server.services.nautilus_bridge.market_data import to_nautilus_instrument
    from tests.server.test_nautilus_bridge_roll_route import _contract_spec

    receipt = {
        "instrument_id": "SIGABC.CFFEX",
        "bar_type": "SIGABC.CFFEX-1-MINUTE-LAST-EXTERNAL",
        "route_observations": [
            {
                "contract_uid": "CFFEX|F|T|2403",
                "instrument_id": "T2403.CFFEX",
                "effective_at_ns": 10,
            },
            {
                "contract_uid": "CFFEX|F|T|2406",
                "pre_contract_uid": "CFFEX|F|T|2403",
                "post_contract_uid": "CFFEX|F|T|2406",
                "pre_instrument_id": "T2403.CFFEX",
                "post_instrument_id": "T2406.CFFEX",
                "effective_at_ns": 20,
            },
        ],
    }
    physical = to_nautilus_instrument(_contract_spec("2403"))
    execution_opened = {"contract": (None, None, {}, physical)}
    routes = ({
        "product_ref": "series:T",
        "execution_catalog_key": "contract",
    },)
    operators = [
        {
            "schema_version": 1, "method": "ratio", "direction": direction,
            "price_basis": "previous_trading_day_close",
            "anchor": anchor,
            "ratio_numerator": "previous_active_contract_end_close",
            "ratio_denominator": "new_contract_previous_trading_day_close",
        }
        for direction, anchor in (("forward", "latest_contract"), ("backward", "first_contract"))
    ]
    bar_types, encoded, stream_map, additions = _native_signal_bar_inputs(
        {"series:T": (None, None, receipt, None)},
        {
            "columns": ["CLOSE", "CLOSE", "CLOSE"],
            "column_streams": [-1, 0, 1],
            "adjustment_operators": operators,
        },
        execution_opened,
        routes,
        adjustment_ratio_overrides={
            "series:T": {
                (
                    "CFFEX|F|T|2406", 20,
                    "previous_active_contract_end_close|"
                    "new_contract_previous_trading_day_close",
                ): ("100", "200"),
            },
        },
    )

    assert len(bar_types) == 3
    assert bar_types[0] == receipt["bar_type"]
    assert len(set(bar_types)) == 3
    assert json.loads(stream_map) == {"stream_count": 3, "field_streams": [0, 1, 2]}
    assert [item["continuous_future_adjustment_mode"] for item in json.loads(encoded)[1:]] == [
        "BACKWARD_RATIO", "FORWARD_RATIO",
    ]
    adjustment_params = json.loads(encoded)[1:]
    assert [item["continuous_future_transitions"][0] for item in adjustment_params] == [
        {
            "transition_time_ns": 10,
            "pre_instrument_id": "T2403.CFFEX",
            "post_instrument_id": "T2403.CFFEX",
            "pre_price": "1",
            "post_price": "1",
        },
    ] * 2
    assert [item["continuous_future_transitions"][1]["pre_instrument_id"]
            for item in adjustment_params] == ["T2403.CFFEX"] * 2
    assert [item["continuous_future_transitions"][1]["post_instrument_id"]
            for item in adjustment_params] == ["T2406.CFFEX"] * 2
    assert len(additions) == 2
    assert len({str(item.id) for item in additions}) == 2
    assert all("INTERNAL@1-MINUTE-EXTERNAL" in value for value in bar_types[1:])


def test_real_group_strategy_runs_across_two_products(tmp_path):
    require_nautilus()
    import pytest
    pytest.importorskip("pyarrow")
    (tmp_path / "T").mkdir()
    (tmp_path / "TL").mkdir()
    inputs = {
        "T": _real_catalog(tmp_path / "T", code="T", month="2403"),
        "TL": _real_catalog(tmp_path / "TL", code="TL", month="2406"),
    }
    from server.services.nautilus_bridge.replay import catalog_replay
    assert not hasattr(catalog_replay, "iter_catalog_bar_batches")
    import csv
    outcomes = {}
    for factor_mode in ("incremental", "precomputed"):
        output_dir = tmp_path / f"group-{factor_mode}"
        trace_path = tmp_path / f"group-{factor_mode}.jsonl"
        execution_plan = _sizing_execution_plan(
            10_000_000, ("FactorFamily-000",), factor_mode=factor_mode,
        )
        result = run_strategy_family_replay(
            inputs=inputs, factor_bindings={"signal": CLOSE},
            factor_refs={"signal": "factor:v2:" + "a" * 43},
            family=CrossSectionalGroup(split_count=2, group_index=1),
            output_dir=output_dir, max_bars=8, batch_minutes=3,
            factor_mode=factor_mode, execution_plan=execution_plan,
            trace_path=trace_path,
        )
        assert result["products"] == ["T", "TL"]
        assert result["bars"] == 16
        assert result["publications"] == {"signal": 8}
        assert result["factor_actors"] == 1
        assert result["python_factor_bar_callbacks"] == 0
        assert result["strategy_publications"] == [8]
        assert result["batch_count"] >= 2
        assert result["max_batch_bars"] <= 6
        assert result["orders"] >= 1
        assert result["factor_mode"] == factor_mode
        assert result["factor_precompute_passes"] == (1 if factor_mode == "precomputed" else 0)
        assert result["precomputed_factor_rows"] == (8 if factor_mode == "precomputed" else 0)
        assert (output_dir / "tearsheet.html").is_file()
        with (output_dir / "fills.csv").open(newline="", encoding="utf-8") as stream:
            fills = [
                tuple(row[field] for field in (
                    "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
                ))
                for row in csv.DictReader(stream)
            ]
        outcomes[factor_mode] = {
            "result": result,
            "trace": trace_path.read_text(encoding="utf-8"),
            "fills": fills,
        }
    assert outcomes["incremental"]["trace"] == outcomes["precomputed"]["trace"]
    assert outcomes["incremental"]["fills"] == outcomes["precomputed"]["fills"]
    assert outcomes["incremental"]["result"]["orders"] == outcomes["precomputed"]["result"]["orders"]


def test_precompute_and_trading_replay_share_explicit_catalog_memory_budget(
    tmp_path, monkeypatch,
):
    require_nautilus()
    pytest.importorskip("pyarrow")
    (tmp_path / "T").mkdir()
    catalog = _real_catalog(tmp_path / "T", code="T", month="2403")
    from server.services.nautilus_bridge.replay import factor_precompute, strategy as bridge

    observed = []
    original_precompute = factor_precompute.replay_catalog_batches
    original_trading = bridge.replay_catalog_batches

    def record_budget(original):
        def replay(*args, **kwargs):
            observed.append((kwargs["query_memory_limit_bytes"], kwargs["max_batch_bars"]))
            return original(*args, **kwargs)

        return replay

    monkeypatch.setattr(
        factor_precompute, "replay_catalog_batches", record_budget(original_precompute),
    )
    monkeypatch.setattr(bridge, "replay_catalog_batches", record_budget(original_trading))
    run_strategy_family_replay(
        inputs={"T": catalog},
        factor_bindings={"signal": CLOSE_RAW},
        factor_refs={"signal": "factor:v2:" + "f" * 43},
        family=CrossSectionalGroup(2, 1),
        output_dir=tmp_path / "bounded-replay",
        max_bars=8,
        factor_mode="precomputed",
        execution_plan=_sizing_execution_plan(
            10_000_000, ("FactorFamily-000",), factor_mode="precomputed",
        ),
        query_memory_limit_bytes=64 * 1024 * 1024,
        max_batch_bars=17,
    )

    assert observed == [(64 * 1024 * 1024, 17)] * 2


@pytest.mark.parametrize(("source_count", "expected_bytes"), [
    (1, 128 * 1024 * 1024),
    (10, 128 * 1024 * 1024),
    (12, 144 * 1024 * 1024),
    (24, 256 * 1024 * 1024),
    (100, 256 * 1024 * 1024),
])
def test_catalog_query_memory_budget_scales_to_source_count_with_a_hard_cap(
    source_count, expected_bytes,
):
    from server.services.nautilus_bridge.replay.budgets import catalog_query_memory_budget

    assert catalog_query_memory_budget(source_count) == expected_bytes
    for invalid in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="at least one source"):
            catalog_query_memory_budget(invalid)


@pytest.mark.parametrize("position_policy", [
    "rebalance_to_target",
    "buy_and_hold",
    "incremental_buy_and_hold_fixed_leverage",
])
def test_real_group_position_policies_are_consumed_in_both_factor_modes(
    tmp_path, position_policy,
):
    require_nautilus()
    pytest.importorskip("pyarrow")
    (tmp_path / "T").mkdir()
    (tmp_path / "TL").mkdir()
    inputs = {
        "T": _real_catalog(tmp_path / "T", code="T", month="2403"),
        "TL": _real_catalog(tmp_path / "TL", code="TL", month="2406"),
    }
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        output = tmp_path / f"{position_policy}-{mode}"
        trace = tmp_path / f"{position_policy}-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs=inputs,
            factor_bindings={"signal": CLOSE},
            factor_refs={"signal": "factor:v2:" + "d" * 43},
            family=CrossSectionalGroup(
                2, 1, position_policy=position_policy,
            ),
            output_dir=output,
            max_bars=8,
            batch_minutes=4,
            factor_mode=mode,
            execution_plan=_sizing_execution_plan(
                10_000_000, ("FactorFamily-000",), factor_mode=mode,
            ),
            trace_path=trace,
        )
        assert result["strategy_publications"] == [8]
        assert result["orders"] >= 1
        fills = _semantic_fills(output / "fills.csv")
        if position_policy == "buy_and_hold":
            # Two products split into two groups select one contract. A held
            # target is established once; later factor publications must not
            # resize it back to the frozen target weight.
            assert result["orders"] == 1
            assert {row["order_side"].lower() for row in fills} == {"buy"}
        outcomes[mode] = (
            trace.read_text(encoding="utf-8"),
            fills,
        )
    assert outcomes["incremental"] == outcomes["precomputed"]


@pytest.mark.parametrize("transform", ["proportional", "inverse"])
def test_real_group_factor_sizing_role_runs_in_both_factor_modes(tmp_path, transform):
    require_nautilus()
    pytest.importorskip("pyarrow")
    inputs = {}
    for label, code, month in (
        ("T", "T", "2403"), ("TL", "TL", "2406"),
        ("TF", "TF", "2403"), ("TS", "TS", "2403"),
    ):
        (tmp_path / label).mkdir()
        inputs[label] = _real_catalog(tmp_path / label, code=code, month=month)
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        output = tmp_path / f"factor-sizing-{transform}-{mode}"
        trace = tmp_path / f"factor-sizing-{transform}-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs=inputs,
            factor_bindings={"signal": CLOSE, "sizing": CLOSE_RAW},
            factor_refs={
                "signal": "factor:v2:" + "5" * 43,
                "sizing": "factor:v2:" + "6" * 43,
            },
            family=CrossSectionalGroup(
                2, 1, allocation_policy="factor_sizing",
                sizing_transform=transform,
            ),
            output_dir=output,
            max_bars=8,
            factor_mode=mode,
            execution_plan=_sizing_execution_plan(
                10_000_000, ("FactorFamily-000",), factor_mode=mode,
            ),
            trace_path=trace,
        )
        assert result["factor_roles"] == ["signal", "sizing"]
        assert result["strategy_publications"] == [8]
        assert result["orders"] > 0
        outcomes[mode] = (
            trace.read_text(encoding="utf-8"),
            _semantic_fills(output / "fills.csv"),
        )
    assert outcomes["incremental"] == outcomes["precomputed"]


def test_real_inverse_volatility_weights_are_rust_factor_outputs_in_both_modes(tmp_path):
    require_nautilus()
    pytest.importorskip("pyarrow")
    inputs = {}
    for label, code, month in (
        ("T", "T", "2403"), ("TL", "TL", "2406"),
        ("TF", "TF", "2403"), ("TS", "TS", "2403"),
    ):
        (tmp_path / label).mkdir()
        inputs[label] = _real_catalog(tmp_path / label, code=code, month=month)
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        output = tmp_path / f"inverse-volatility-{mode}"
        trace = tmp_path / f"inverse-volatility-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs=inputs,
            factor_bindings={"signal": CLOSE},
            factor_refs={"signal": "factor:v2:" + "7" * 43},
            family=CrossSectionalGroup(
                2, 1, allocation_policy="inverse_volatility",
                volatility_lookback=3,
                volatility_warmup="equal_notional",
            ),
            output_dir=output,
            max_bars=8,
            factor_mode=mode,
            execution_plan=_sizing_execution_plan(
                10_000_000, ("FactorFamily-000",), factor_mode=mode,
            ),
            trace_path=trace,
        )
        assert result["strategy_publications"] == [8]
        assert result["orders"] > 0
        assert result["factor_mode"] == mode
        assert "_volatility" not in result["strategy_output_slots"]["FactorFamily-000"]
        assert "_volatility" not in result["strategy_factor_refs"]["FactorFamily-000"]
        outcomes[mode] = (
            trace.read_text(encoding="utf-8"),
            _semantic_fills(output / "fills.csv"),
        )
    assert outcomes["incremental"] == outcomes["precomputed"]


def test_real_equal_margin_allocation_runs_in_both_factor_modes(tmp_path):
    require_nautilus()
    pytest.importorskip("pyarrow")
    inputs = {}
    for label, code, month in (
        ("T", "T", "2403"), ("TL", "TL", "2406"),
        ("TF", "TF", "2403"), ("TS", "TS", "2403"),
    ):
        (tmp_path / label).mkdir()
        inputs[label] = _real_catalog(tmp_path / label, code=code, month=month)
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        output = tmp_path / f"equal-margin-{mode}"
        result = run_strategy_family_replay(
            inputs=inputs,
            factor_bindings={"signal": CLOSE},
            factor_refs={"signal": "factor:v2:" + "8" * 43},
            family=CrossSectionalGroup(2, 1, allocation_policy="equal_margin"),
            output_dir=output,
            max_bars=8,
            factor_mode=mode,
            execution_plan=_sizing_execution_plan(
                10_000_000, ("FactorFamily-000",), factor_mode=mode,
            ),
        )
        assert result["strategy_publications"] == [8]
        assert result["orders"] > 0
        outcomes[mode] = _semantic_fills(output / "fills.csv")
    assert outcomes["incremental"] == outcomes["precomputed"]


def test_real_group_membership_change_trigger_is_consumed_by_rust_family(tmp_path):
    import csv

    require_nautilus()
    pytest.importorskip("pyarrow")
    (tmp_path / "T").mkdir()
    catalog = _real_catalog(tmp_path / "T", code="T", month="2403")
    result = run_strategy_family_replay(
        inputs={"T": catalog},
        factor_bindings={"signal": CLOSE},
        factor_refs={"signal": "factor:v2:" + "e" * 43},
        family=CrossSectionalGroup(
            2, 2, rebalance_trigger="membership_change",
        ),
        output_dir=tmp_path / "membership-change",
        max_bars=8,
        execution_plan=_sizing_execution_plan(10_000_000, ("FactorFamily-000",)),
    )
    assert result["strategy_publications"] == [8]
    assert result["orders"] == 1
    with (tmp_path / "membership-change" / "fills.csv").open(
        newline="", encoding="utf-8",
    ) as stream:
        fills = list(csv.DictReader(stream))
    assert fills
    assert {row["order_side"].lower() for row in fills} == {"buy"}


def test_real_t_group_target_weight_uses_instrument_lot_rounding(tmp_path):
    """Verify Rust/Nautilus target sizing on real T Bars."""
    require_nautilus()
    pytest.importorskip("pyarrow")
    (tmp_path / "T").mkdir()
    inputs = {
        "T": _real_catalog(tmp_path / "T", code="T", month="2403", count=8),
    }

    import pandas as pd
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input
    _folder, catalog, receipt, _instrument = _load_input(inputs["T"])
    bars = catalog.query_bars(identifiers=[receipt["bar_type"]])
    first_close = Decimal(str(bars[0].close))
    lot_size = Decimal(str(_instrument.lot_size or _instrument.size_increment))
    expected_contracts = _floor_to_lot(
        Decimal("10000000")
        / (first_close * Decimal(str(_instrument.multiplier))),
        lot_size,
    )
    execution_plan = _sizing_execution_plan(
        10_000_000, ("FactorFamily-000",), factor_mode="precomputed",
    )

    result = run_strategy_family_replay(
        inputs=inputs,
        factor_bindings={"signal": CLOSE},
        factor_refs={"signal": "factor:v2:" + "a" * 43},
        family=CrossSectionalGroup(split_count=2, group_index=2),
        output_dir=tmp_path / "sized-group",
        max_bars=8,
        batch_minutes=4,
        execution_plan=execution_plan,
    )
    fills = pd.read_csv(tmp_path / "sized-group" / "fills.csv")
    assert result["orders"] >= 1
    assert not fills.empty
    t_fills = fills.loc[fills["instrument_id"] == "T2403.CFFEX"]
    assert not t_fills.empty
    assert Decimal(str(t_fills.iloc[0]["last_qty"])) == expected_contracts


def test_real_group_screen_filters_before_ranking_and_matches_factor_mode(
    tmp_path,
):
    require_nautilus()
    pytest.importorskip("pyarrow")
    (tmp_path / "T").mkdir()
    (tmp_path / "TL").mkdir()
    inputs = {
        "T": _real_catalog(tmp_path / "T", code="T", month="2403"),
        "TL": _real_catalog(tmp_path / "TL", code="TL", month="2406"),
    }
    baseline_plan = _sizing_execution_plan(
        10_000_000, ("FactorFamily-000",), factor_mode="incremental",
    )
    factor_refs = {
        "signal": "factor:v2:" + "e" * 43,
        "screen": "factor:v2:" + "f" * 43,
    }
    baseline = run_strategy_family_replay(
        inputs=inputs,
        factor_bindings={"signal": CLOSE},
        factor_refs={"signal": factor_refs["signal"]},
        family=CrossSectionalGroup(2, 1),
        output_dir=tmp_path / "baseline-incremental",
        max_bars=8,
        factor_mode="incremental",
        execution_plan=baseline_plan,
    )
    outcomes = {}
    traces = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"screened-{mode}.jsonl"
        execution_plan = _sizing_execution_plan(
            10_000_000, ("FactorFamily-000",), factor_mode=mode,
        )
        outcomes[mode] = run_strategy_family_replay(
            inputs=inputs,
            factor_bindings={"signal": CLOSE, "screen": CLOSE - CLOSE},
            factor_refs=factor_refs,
            family=CrossSectionalGroup(2, 1, "gte", 1.0, 0.0),
            output_dir=tmp_path / f"screened-{mode}",
            max_bars=8,
            factor_mode=mode,
            trace_path=trace,
            execution_plan=execution_plan,
        )
        traces[mode] = trace.read_text(encoding="utf-8")

    assert baseline["orders"] >= 1
    assert traces["incremental"] == traces["precomputed"]
    assert outcomes["incremental"]["factor_precompute_passes"] == 0
    assert outcomes["precomputed"]["factor_precompute_passes"] == 1
    for mode, screened in outcomes.items():
        assert screened["factor_roles"] == ["screen", "signal"]
        assert screened["publications"] == {"signal": 8, "screen": 8}
        assert screened["orders"] == 0
        assert screened["python_factor_bar_callbacks"] == 0
        assert screened["factor_mode"] == mode
    assert (tmp_path / "screened-incremental" / "fills.csv").read_text(encoding="utf-8") == (
        tmp_path / "screened-precomputed" / "fills.csv"
    ).read_text(encoding="utf-8")


def test_real_group_ranking_role_uses_its_own_alpha_output_in_both_modes(tmp_path):
    require_nautilus()
    pytest.importorskip("pyarrow")
    inputs = {}
    for label, code, month in (("T", "T", "2403"), ("TL", "TL", "2406")):
        (tmp_path / label).mkdir()
        inputs[label] = _real_catalog(tmp_path / label, code=code, month=month)
    bindings = {"signal": CLOSE, "ranking": -CLOSE}
    refs = {
        "signal": "factor:v2:" + "1" * 43,
        "ranking": "factor:v2:" + "2" * 43,
    }
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        output = tmp_path / f"ranking-{mode}"
        result = run_strategy_family_replay(
            inputs=inputs,
            factor_bindings=bindings,
            factor_refs=refs,
            family=CrossSectionalGroup(2, 1),
            output_dir=output,
            max_bars=8,
            factor_mode=mode,
            execution_plan=_sizing_execution_plan(
                10_000_000, ("FactorFamily-000",), factor_mode=mode,
            ),
            inspect_outputs=True,
        )
        slots = result["strategy_output_slots"]["FactorFamily-000"]
        assert result["factor_roles"] == ["ranking", "signal"]
        assert set(slots) == {"ranking", "signal"}
        assert slots["ranking"] != slots["signal"]
        assert result["strategy_factor_refs"]["FactorFamily-000"] == refs
        assert result["orders"] >= 1
        outcomes[mode] = (
            result["latest_outputs"], _semantic_fills(output / "fills.csv"),
        )
    assert outcomes["incremental"] == outcomes["precomputed"]


def test_real_threshold_family_consumes_signal_and_creates_orders(tmp_path):
    require_nautilus()
    import pandas as pd
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input

    source = _real_catalog(tmp_path, count=8)
    _folder, catalog, receipt, instrument = _load_input(source)
    first_close = Decimal(str(catalog.query_bars(identifiers=[receipt["bar_type"]])[0].close))
    lot_size = Decimal(str(instrument.lot_size or instrument.size_increment))
    expected_contracts = _floor_to_lot(
        Decimal("5000000")
        / (first_close * Decimal(str(instrument.multiplier))),
        lot_size,
    )
    execution_plan = _sizing_execution_plan(10_000_000, ("FactorFamily-000",))
    result = run_strategy_family_replay(
        inputs={"T": source},
        factor_bindings={"signal": CLOSE},
        factor_refs={"signal": "factor:v2:" + "a" * 43},
        family=ThresholdState(entry=1, exit=0),
        output_dir=tmp_path / "threshold-reports", max_bars=8,
        execution_plan=execution_plan,
    )
    assert result["publications"] == {"signal": 8}
    assert result["factor_actors"] == 1
    assert result["python_factor_bar_callbacks"] == 0
    assert result["strategy_publications"] == [8]
    assert result["orders"] == 1
    fills = pd.read_csv(tmp_path / "threshold-reports" / "fills.csv")
    assert not fills.empty
    assert Decimal(str(fills.iloc[0]["last_qty"])) == expected_contracts


def test_real_threshold_family_binds_distinct_entry_and_exit_factor_outputs(tmp_path):
    require_nautilus()
    source = _real_catalog(tmp_path, count=8)
    result = run_strategy_family_replay(
        inputs={"T": source},
        factor_bindings={
            "signal": CLOSE_RAW,
            "entry": AlphaColumnRef(DataColumn.HIGH),
            "exit": OPEN_RAW,
        },
        factor_refs={
            "signal": "factor:v2:" + "a" * 43,
            "entry": "factor:v2:" + "b" * 43,
            "exit": "factor:v2:" + "c" * 43,
        },
        family=ThresholdState(entry=1, exit=0, side_mode="long_only"),
        output_dir=tmp_path / "threshold-role-reports", max_bars=8,
        execution_plan=_sizing_execution_plan(10_000_000, ("FactorFamily-000",)),
        inspect_outputs=True,
    )

    slots = result["strategy_output_slots"]["FactorFamily-000"]
    assert set(slots) == {"signal", "entry", "exit"}
    assert len({slots[role] for role in slots}) == 3
    assert result["orders"] >= 1


def test_native_quantile_threshold_replay_matches_precomputed_and_incremental_t_tl(tmp_path):
    """Match the linear legacy oracle and both Alpha execution modes on T/TL."""
    import csv

    require_nautilus()
    pytest.importorskip("pyarrow")
    (tmp_path / "T").mkdir()
    (tmp_path / "TL").mkdir()
    inputs = {
        "T": _real_catalog(tmp_path / "T", code="T", month="2403", count=64),
        "TL": _real_catalog(tmp_path / "TL", code="TL", month="2406", count=64),
    }
    close = AlphaColumnRef(DataColumn.CLOSE)
    open_ = AlphaColumnRef(DataColumn.OPEN)
    entry = close / close.shift(1) - 1
    exit_ = open_ / open_.shift(1) - 1
    executions = {}
    oracle_targets = {}
    for mode in ("incremental", "precomputed"):
        output_dir = tmp_path / f"threshold-quantile-{mode}"
        trace_path = tmp_path / f"threshold-quantile-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs=inputs,
            factor_bindings={
                "signal": entry,
                "entry": entry,
                "exit": exit_,
            },
            factor_refs={
                "signal": "factor:v2:" + "a" * 43,
                "entry": "factor:v2:" + "b" * 43,
                "exit": "factor:v2:" + "c" * 43,
            },
            family=ThresholdState(
                entry=0,
                exit=0,
                side_mode="long_short",
                threshold_mode="cross_section_quantile",
                quantile_entry=0.8,
                quantile_exit=0.6,
            ),
            output_dir=output_dir,
            max_bars=64,
            batch_minutes=3,
            factor_mode=mode,
            trace_path=trace_path,
            execution_plan=_sizing_execution_plan(
                10_000_000, ("FactorFamily-000",), factor_mode=mode,
            ),
            inspect_outputs=True,
        )

        assert result["products"] == ["T", "TL"]
        assert result["factor_actors"] == 1
        assert result["python_factor_bar_callbacks"] == 0
        assert result["strategy_publications"] == [64]
        assert result["orders"] >= 2
        assert result["factor_mode"] == mode
        assert result["factor_precompute_passes"] == (1 if mode == "precomputed" else 0)
        assert (output_dir / "tearsheet.html").is_file()
        with (output_dir / "fills.csv").open(newline="", encoding="utf-8") as stream:
            fills = list(csv.DictReader(stream))
        assert fills
        assert {row["order_side"].upper() for row in fills} >= {"BUY", "SELL"}
        slots = result["strategy_output_slots"]["FactorFamily-000"]
        expected_timestamps, expected_targets = threshold_quantile_target_oracle(
            trace_path,
            slots=slots,
            products=("T", "TL"),
            q_entry=0.8,
            q_exit=0.6,
        )
        oracle_targets[mode] = (expected_timestamps, expected_targets)
        assert_threshold_orders_follow_oracle(
            output_dir,
            timestamps=expected_timestamps,
            targets=expected_targets,
            products=("T", "TL"),
        )
        executions[mode] = (
            result["latest_outputs"],
            trace_path.read_text(encoding="utf-8"),
            _semantic_fills(output_dir / "fills.csv"),
        )

    assert executions["incremental"] == executions["precomputed"]
    assert oracle_targets["incremental"] == oracle_targets["precomputed"]


def test_precomputed_and_incremental_modes_match_native_factor_and_trade_replay(tmp_path):
    """Precompute must finish the Rust factor series before the trading replay."""
    import csv

    require_nautilus()
    (tmp_path / "shared-source").mkdir()
    source = _real_catalog(tmp_path / "shared-source", count=8)
    executions = {}
    traces = {}
    for mode in ("incremental", "precomputed"):
        execution_plan = _sizing_execution_plan(
            10_000_000, ("FactorFamily-000",), factor_mode=mode,
        )
        result = run_strategy_family_replay(
            inputs={"T": source},
            factor_bindings={"signal": CLOSE.rolling(3).semantics(min_periods=1).mean()},
            factor_refs={"signal": "factor:v2:" + "b" * 43},
            family=ThresholdState(entry=1, exit=0),
            output_dir=tmp_path / f"{mode}-reports",
            max_bars=8,
            batch_minutes=3,
            factor_mode=mode,
            trace_path=tmp_path / f"{mode}-factors.jsonl",
            execution_plan=execution_plan,
        )
        executions[mode] = result
        traces[mode] = (tmp_path / f"{mode}-factors.jsonl").read_text(encoding="utf-8")

    assert traces["precomputed"] == traces["incremental"]
    assert executions["precomputed"]["precomputed_factor_rows"] == 8
    assert executions["precomputed"]["factor_precompute_passes"] == 1
    assert executions["precomputed"]["trading_replay_passes"] == 1
    assert executions["incremental"]["factor_precompute_passes"] == 0
    assert executions["incremental"]["trading_replay_passes"] == 1
    assert executions["precomputed"]["orders"] == executions["incremental"]["orders"]
    assert executions["precomputed"]["orders"] > 0
    for mode in ("incremental", "precomputed"):
        with (tmp_path / f"{mode}-reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            rows = list(csv.DictReader(stream))
        executions[mode]["fills"] = [
            tuple(row[field] for field in ("instrument_id", "order_side", "last_qty", "last_px", "ts_event"))
            for row in rows
        ]
    assert executions["precomputed"]["fills"] == executions["incremental"]["fills"]


def test_frozen_daily_signal_schedule_has_exact_event_freshness_in_both_modes(tmp_path):
    """Calendar close events, values and trading actions agree across modes."""
    import csv
    from dataclasses import replace
    from types import SimpleNamespace

    require_nautilus()
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input
    from server.services.nautilus_bridge.config import FrozenSignalSchedule

    (tmp_path / "daily-schedule").mkdir()
    source = _real_catalog(tmp_path / "daily-schedule", count=8)
    _folder, catalog, receipt, _instrument = _load_input(source)
    bars = catalog.query_bars(identifiers=[receipt["bar_type"]])
    times = [int(bar.ts_event) for bar in bars]
    calendar = SimpleNamespace(sessions=(
        SimpleNamespace(start_ns=times[0], end_ns=times[3]),
        SimpleNamespace(start_ns=times[4], end_ns=times[-1]),
    ))

    outcomes = {}
    for mode in ("incremental", "precomputed"):
        plan = replace(
            _sizing_execution_plan(10_000_000, ("FactorFamily-000",), factor_mode=mode),
            signal_schedule=FrozenSignalSchedule("1d", "last", "end"),
        )
        trace = tmp_path / f"daily-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source},
            factor_bindings={"signal": CLOSE},
            factor_refs={"signal": "factor:v2:" + "d" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"daily-{mode}-reports",
            max_bars=8, batch_minutes=3, execution_plan=plan,
            session_calendar=calendar, trace_path=trace, factor_mode=mode,
        )
        rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
        outcomes[mode] = {"result": result, "rows": rows}
        assert [row["freshness"][0] for row in rows] == [0, 0, 0, 1, 0, 0, 0, 1]
        assert result["strategy_publications"] == [8]
        assert result["factor_precompute_passes"] == (1 if mode == "precomputed" else 0)

    incremental = outcomes["incremental"]
    precomputed = outcomes["precomputed"]
    assert incremental["rows"] == precomputed["rows"]
    assert incremental["result"]["orders"] == precomputed["result"]["orders"]
    for mode in ("incremental", "precomputed"):
        with (tmp_path / f"daily-{mode}-reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            outcomes[mode]["fills"] = [
                tuple(row[field] for field in (
                    "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
                ))
                for row in csv.DictReader(stream)
            ]
    assert incremental["fills"] == precomputed["fills"]


@pytest.mark.parametrize("operation", ["corr", "cov"])
def test_alpha_vendor_factor_graph_matches_both_native_modes(
    tmp_path, operation,
):
    """Alpha-owned plans and the compatibility graph share one native contract."""
    require_nautilus()
    (tmp_path / "alpha-source").mkdir()
    source = _real_catalog(tmp_path / "alpha-source", count=8)
    expression = getattr(
        CLOSE_RAW.rolling(3).semantics(min_periods=2), operation,
    )(OPEN_RAW)
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"{operation}-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + ("f" if operation == "corr" else "e") * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"{operation}-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    assert outcomes["incremental"][1] == outcomes["precomputed"][1]
    assert outcomes["incremental"][0]["python_factor_bar_callbacks"] == 0
    assert outcomes["precomputed"][0]["python_factor_bar_callbacks"] == 0
    assert outcomes["incremental"][0]["factor_precompute_passes"] == 0
    assert outcomes["precomputed"][0]["factor_precompute_passes"] == 1
    assert outcomes["precomputed"][0]["precomputed_factor_rows"] == 8


def test_alpha_vendor_adjustment_matches_compatibility_operator_in_both_modes(tmp_path):
    """Alpha's explicit adjustment inputs reach both native execution modes."""
    require_nautilus()

    (tmp_path / "alpha-adjustment-source").mkdir()
    source = _real_catalog(tmp_path / "alpha-adjustment-source", count=8)
    alpha_expression = adjust_column(
        CLOSE_RAW, ContinuousAdjustmentOperator(), direction="forward",
        ratio_numerator=CLOSE_RAW, ratio_denominator=CLOSE_RAW,
    )
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"adjustment-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": alpha_expression},
            factor_refs={"signal": "factor:v2:" + "a" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"adjustment-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    assert outcomes["incremental"][1] == outcomes["precomputed"][1]
    assert outcomes["precomputed"][0]["factor_precompute_passes"] == 1
    assert outcomes["precomputed"][0]["precomputed_factor_rows"] == 8


def test_term_curve_custom_data_matches_precomputed_and_incremental_native_replay(tmp_path):
    """Source snapshots reach Alpha's plan in both native replay modes."""
    import csv

    require_nautilus()
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input
    from server.services.nautilus_bridge.term_curve_data import (
        make_term_curve_snapshot, write_term_curve_catalog,
    )
    from traderesearch_data.nautilus import TermCurveCatalogRef

    (tmp_path / "term-source").mkdir()
    source = _real_catalog(tmp_path / "term-source", count=8)
    first_available = int(_load_input(source)[2]["first_available_ns"])
    snapshot_time = first_available - 1
    initial_curve = make_term_curve_snapshot(
        product_ref="T", column="CLOSE",
        days_to_maturity=[30.0, 90.0], values=[103.0, 101.0],
        ts_event=snapshot_time, ts_init=snapshot_time,
    )
    refreshed_at = first_available + 2 * 60_000_000_000 + 1
    refreshed_curve = make_term_curve_snapshot(
        product_ref="T", column="CLOSE",
        days_to_maturity=[30.0, 90.0], values=[105.0, 101.0],
        ts_event=refreshed_at - 1, ts_init=refreshed_at,
    )
    curve_receipt = write_term_curve_catalog(
        (initial_curve, refreshed_curve), tmp_path / "source-term-curves",
    )
    curve_ref = TermCurveCatalogRef(
        authority="source-installation", bundle_id="source-bundle",
        bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        signal_member_id="signals", member_id="curves",
        source_product_ref="T", product_ref="T", installation_ref="",
        manager_id="", node_id="", source_revision="sha256:" + "b" * 64,
        catalog_dir=curve_receipt["root"], columns=("CLOSE",),
        catalog_files=tuple((
            str(item["path"]), str(item["type_name"]),
            int(item["bytes"]), str(item["sha256"]),
        ) for item in curve_receipt["receipt"]["catalog_files"]),
        count=int(curve_receipt["count"]),
        first_available_ns=int(curve_receipt["first_available_ns"]),
        last_available_ns=int(curve_receipt["last_available_ns"]),
    )
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace_path = tmp_path / f"term-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source},
            factor_bindings={"signal": alpha_term_spread(near_rank=0, far_rank=1)},
            factor_refs={"signal": "factor:v2:" + "d" * 43},
            family=ThresholdState(entry=1.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"term-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode,
            term_curve_catalogs=(curve_ref.replay_input(),), trace_path=trace_path,
            execution_plan=_sizing_execution_plan(
                10_000_000, ("FactorFamily-000",), factor_mode=mode,
            ),
        )
        outcomes[mode] = {
            "result": result,
            "trace": trace_path.read_text(encoding="utf-8"),
        }
        with (tmp_path / f"term-{mode}-reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            rows = list(csv.DictReader(stream))
        outcomes[mode]["fills"] = [
            tuple(row[field] for field in (
                "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
            ))
            for row in rows
        ]

    incremental = outcomes["incremental"]
    precomputed = outcomes["precomputed"]
    assert incremental["trace"] == precomputed["trace"]
    assert incremental["result"]["factor_mode"] == "incremental"
    assert precomputed["result"]["factor_mode"] == "precomputed"
    assert incremental["result"]["factor_precompute_passes"] == 0
    assert precomputed["result"]["factor_precompute_passes"] == 1
    assert precomputed["result"]["precomputed_factor_rows"] == 8
    assert incremental["result"]["orders"] == precomputed["result"]["orders"] > 0
    assert incremental["fills"] == precomputed["fills"]
    values = [
        value
        for row in map(json.loads, incremental["trace"].splitlines())
        for value in row.get("values", ())
    ]
    assert values == pytest.approx([2.0] * 3 + [4.0] * 5)


@pytest.mark.parametrize("operation", ["corr", "cov"])
def test_precomputed_bridge_replays_pair_rolling_factor_in_rust(tmp_path, operation):
    """Pair rolling factors use the same native plan in precompute and live replay."""
    require_nautilus()
    (tmp_path / "shared-source").mkdir()
    source = _real_catalog(tmp_path / "shared-source", count=8)
    expression = getattr(
        CLOSE_RAW.rolling(3).semantics(min_periods=2), operation,
    )(OPEN_RAW)
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"{operation}-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={
                "signal": "factor:v2:" + ("e" if operation == "corr" else "f") * 43,
            },
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"{operation}-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    assert incremental[0]["factor_precompute_passes"] == 0
    assert precomputed[0]["factor_precompute_passes"] == 1
    assert precomputed[0]["precomputed_factor_rows"] == 8
    assert precomputed[0]["factor_precompute_replay"]["bars"] == 8
    assert all(item[0]["python_factor_bar_callbacks"] == 0 for item in outcomes.values())
    rows = [json.loads(line) for line in precomputed[1].splitlines()]
    assert len(rows) == 8
    assert all(len(row["values"]) == 1 for row in rows)


@pytest.mark.parametrize("operation", ["argmax", "linreg_r2"])
def test_precomputed_bridge_replays_single_rolling_factor_in_rust(tmp_path, operation):
    """Single-input extrema and regression share native precompute/live semantics."""
    require_nautilus()
    (tmp_path / "shared-source").mkdir()
    source = _real_catalog(tmp_path / "shared-source", count=8)
    expression = getattr(CLOSE_RAW.rolling(3), operation)()
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"{operation}-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + "b" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"{operation}-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    assert incremental[0]["factor_precompute_passes"] == 0
    assert precomputed[0]["factor_precompute_passes"] == 1
    assert precomputed[0]["precomputed_factor_rows"] == 8
    assert precomputed[0]["factor_precompute_replay"]["bars"] == 8
    assert all(item[0]["python_factor_bar_callbacks"] == 0 for item in outcomes.values())


def test_precomputed_bridge_replays_alpha_session_scope_factor_in_rust(tmp_path):
    """Alpha's session scope has matching incremental and precomputed results."""
    from alpha.factor import TradingSession, scope_session

    require_nautilus()
    (tmp_path / "shared-source").mkdir()
    source = _real_catalog(tmp_path / "shared-source", count=8)
    receipt = json.loads(
        (source.catalog_dir / "factor_tester_catalog_receipt.json").read_text(
            encoding="utf-8",
        ),
    )
    sessions = tuple(
        TradingSession(int(item["start_ns"]), int(item["end_ns"]), item["trading_day"])
        for item in receipt["session_summaries"]
    )
    expression = CLOSE_RAW.groupby_scope(scope_session(sessions)).mean()
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"session-linreg-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + "e" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"session-linreg-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode,
            trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    assert incremental[0]["python_factor_bar_callbacks"] == 0
    assert precomputed[0]["python_factor_bar_callbacks"] == 0
    assert incremental[0]["factor_precompute_passes"] == 0
    assert precomputed[0]["factor_precompute_passes"] == 1
    assert precomputed[0]["precomputed_factor_rows"] == 8


@pytest.mark.parametrize("basepoint", ["first", "last"])
@pytest.mark.parametrize("scope_anchor", ["start", "end"])
@pytest.mark.parametrize("include_current", [True, False])
@pytest.mark.parametrize("partial", ["drop", "emit"])
def test_precomputed_bridge_replays_alpha_daily_signal_align_in_rust(
    tmp_path, basepoint, scope_anchor, include_current, partial,
):
    """Daily SignalAlign close events agree in both native factor modes."""
    from alpha.factor import TradingSession, scope_trading_day
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input

    require_nautilus()
    (tmp_path / "daily-signal-source").mkdir()
    source = _real_catalog(tmp_path / "daily-signal-source", count=8)
    receipt = json.loads(
        (source.catalog_dir / "factor_tester_catalog_receipt.json").read_text(
            encoding="utf-8",
        ),
    )
    sessions = tuple(
        TradingSession(
            int(item["start_ns"]), int(item["end_ns"]), item["trading_day"],
        )
        for item in receipt["session_summaries"]
    )
    expression = SignalAlign(
        CLOSE_RAW, "1D", scope=scope_trading_day(sessions),
        basepoint=basepoint, scope_anchor=scope_anchor,
        include_current=include_current, partial=partial,
    )
    _folder, catalog, input_receipt, _instrument = _load_input(source)
    source_bars = catalog.query_bars(identifiers=[input_receipt["bar_type"]])
    session_end = int(input_receipt["session_summaries"][-1]["end_ns"])
    eligible = [
        bar for bar in source_bars
        if int(bar.ts_event) < session_end
        or include_current and int(bar.ts_event) == session_end
    ]
    expected_bar = eligible[0] if basepoint == "first" else eligible[-1]
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"daily-signal-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + "d" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"daily-signal-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        rows = [
            json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()
        ]
        outcomes[mode] = (result, rows)
        assert result["factor_actors"] == 1
        assert result["python_factor_bar_callbacks"] == 0
        assert result["factor_precompute_passes"] == (1 if mode == "precomputed" else 0)

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    # This catalog contains one short observed session; its daily close is the
    # last available bar, so no daily value can be published earlier.
    assert [row["freshness"][0] for row in incremental[1]] == [0, 0, 0, 0, 0, 0, 0, 1]
    assert all(row["values"][0] is None for row in incremental[1][:-1])
    assert incremental[1][-1]["values"][0] == pytest.approx(float(expected_bar.close))
    assert precomputed[0]["precomputed_factor_rows"] == 8


def test_frozen_runspec_selects_equivalent_precomputed_and_incremental_replay(
    tmp_path, monkeypatch,
):
    """A formal Job's frozen RunSpec, not a helper override, selects factor timing."""
    import csv
    from types import SimpleNamespace

    from server.services.nautilus_bridge.replay.run_spec import run_strategy_family_run_spec
    from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
    from tests.server.test_nautilus_bridge_config import _minimal_frozen

    require_nautilus()
    shared_source = tmp_path / "shared-source"
    shared_source.mkdir()
    source = _real_catalog(shared_source, count=8)

    class Resolver:
        def __init__(self, **kwargs):
            pass

        def resolve(self, *, factor_ref="", alias=""):
            return SimpleNamespace(expr=CLOSE.rolling(3).semantics(min_periods=1).mean())

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver", Resolver,
    )

    outcomes = {}
    for mode in ("incremental", "precomputed"):
        factor_ref = "factor:v2:" + ("c" if mode == "incremental" else "d") * 43
        job_spec = {
            "_owner": "alice",
            "run_spec": {"configuration": {
                "shared": {"factors": [{"ref": factor_ref}]},
                "analyses": {"backtest": {"execution": {
                    "nautilus_contract": {"settings": _minimal_frozen(
                        factor_mode=mode,
                        factor_warmup={"mode": "disabled", "diagnostic_only": True},
                        instrument_execution_policy=freeze_instrument_execution_policy(
                            preset="basic",
                        ).manifest(),
                    )},
                }}},
            }},
        }
        plan = {
            "strategy": {
                "strategy_id": "strategy:treasuries",
                "kind": "threshold",
                "parameters": {"entry_threshold": 1, "exit_threshold": 0},
                "factor_roles": {"signal": {"ref": factor_ref}},
            },
            "catalog_inputs": {"T": {
                "catalog_dir": str(source.catalog_dir),
                "contract_uid": source.expected_contract_uid,
            }},
            "max_input_bars": 8,
        }
        result = run_strategy_family_run_spec(
            job_spec=job_spec,
            plan=plan,
            output_dir=tmp_path / f"runspec-{mode}-reports",
        )
        outcomes[mode] = result

    assert outcomes["precomputed"]["factor_mode"] == "precomputed"
    assert outcomes["precomputed"]["factor_precompute_passes"] == 1
    assert outcomes["precomputed"]["precomputed_factor_rows"] == 8
    assert outcomes["precomputed"]["precomputed_factor_bytes"] <= outcomes["precomputed"]["precomputed_factor_byte_budget"]
    assert outcomes["precomputed"]["trading_replay_passes"] == 1
    assert outcomes["incremental"]["factor_mode"] == "incremental"
    assert outcomes["incremental"]["factor_precompute_passes"] == 0
    assert outcomes["incremental"]["trading_replay_passes"] == 1
    assert outcomes["precomputed"]["orders"] == outcomes["incremental"]["orders"]
    fills = {}
    for mode in ("incremental", "precomputed"):
        with (tmp_path / f"runspec-{mode}-reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            rows = list(csv.DictReader(stream))
        fills[mode] = [
            tuple(row[field] for field in (
                "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
            ))
            for row in rows
        ]
    assert fills["precomputed"] == fills["incremental"]


def test_real_actor_preserves_source_sampling_phase_for_suffix(tmp_path):
    """A suffix must not shift observed-bar signals when the actor is rebuilt."""
    from decimal import Decimal
    from itertools import islice
    from server.services.nautilus_bridge.replay.catalog_replay import ReplayInput
    from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog
    from server.services.nautilus_bridge.market_data import FuturesContractSpec, iter_minute_bars
    from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
    from tests.nautilus_source_fixture import resolved_contract_minute_source
    require_nautilus()
    source = ROOT / 'data_mink_product/CFFEX_F_T_2403.parquet'
    if not source.is_file():
        pytest.skip('read-only local T source unavailable')
    bars = list(islice(iter_minute_bars(source, batch_size=7), 7))
    assert len(bars) == 7 and bars[5].close != bars[6].close
    spec = FuturesContractSpec(
        instrument_code='T2403', venue='CFFEX', underlying='T',
        price_increment=Decimal('0.005'), price_precision=3, multiplier=Decimal('10000'),
        currency='CNY', activation_ns=1, expiration_ns=2_000_000_000_000_000_000,
        margin_init=Decimal('0.02'), margin_maint=Decimal('0.02'),
        provenance='test-only instrument metadata', resolved_source=resolved_contract_minute_source(),
    )
    catalog = tmp_path / 'suffix'
    receipt = stage_contract_minute_catalog(
        source, catalog, contract_uid='CFFEX|F|T|2403', instrument_spec=spec,
        start_ns=bars[1].clock.interval_end_ns, end_ns=bars[6].clock.interval_end_ns,
        batch_bars=3, max_bars=6,
    )
    assert receipt.source_ordinal_start == 1
    outcomes = {}
    for mode in ('incremental', 'precomputed'):
        trace = tmp_path / f'{mode}.jsonl'
        result = run_strategy_families_replay(
            inputs={'T': ReplayInput(catalog, receipt.contract_uid)},
            strategies=[{'strategy_id': 'phase', 'factor_bindings': {'signal': SignalAlign(CLOSE, '3m')},
                         'factor_refs': {'signal': 'factor:v2:' + 'a' * 43},
                         'family': ThresholdState(entry=1, exit=0)}],
            output_dir=tmp_path / f'{mode}-reports', max_bars=6, batch_minutes=3,
            inspect_outputs=True, bypass_engine_logging=True, factor_mode=mode,
            trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding='utf-8'))
        assert result['factor_actors'] == 1
        assert result['python_factor_bar_callbacks'] == 0
        assert result['factor_precompute_passes'] == (1 if mode == 'precomputed' else 0)
        assert result['latest_outputs']['phase']['signal'][2][0] == pytest.approx(
            float(bars[5].close),
        )

    assert outcomes['incremental'][1] == outcomes['precomputed'][1]


def test_unsupported_python_family_cannot_register_a_callback(tmp_path):
    import pytest
    require_nautilus()
    class PythonFamily:
        def direction(self, value):
            raise AssertionError("Python decision must never execute")
    with pytest.raises(ValueError, match="unsupported native"):
        run_strategy_family_replay(
            inputs={"T": _real_catalog(tmp_path,count=8)}, factor_bindings={"signal":CLOSE},
            factor_refs={"signal":"factor:v2:" + "a"*43}, family=PythonFamily(),
            output_dir=tmp_path/"invalid-reports", max_bars=8)
    assert not (tmp_path/"invalid-reports").exists()


def test_two_real_group_strategies_share_factor_state_and_ranking(tmp_path):
    import pandas as pd
    from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
    require_nautilus()
    for p in ('T','TL'):(tmp_path/p).mkdir()
    inputs={'T':_real_catalog(tmp_path/'T',code='T',month='2403',count=32),
            'TL':_real_catalog(tmp_path/'TL',code='TL',month='2406',count=32)}
    mean=CLOSE.rolling(20).semantics(min_periods=1).mean()
    ref='factor:v2:'+'a'*43
    strategies=[dict(strategy_id=f'Group-{i}',factor_bindings={'signal':mean},factor_refs={'signal':ref},
                     family=CrossSectionalGroup(2,i)) for i in (1,2)]
    outcomes={}
    for mode in ('incremental','precomputed'):
        report_dir=tmp_path/f'{mode}-reports'
        trace_path=tmp_path/f'{mode}-factors.jsonl'
        execution_plan=_sizing_execution_plan(
            10_000_000, ('Group-1','Group-2'), factor_mode=mode,
        )
        result=run_strategy_families_replay(
            inputs=inputs,strategies=strategies,output_dir=report_dir,
            max_bars=32,batch_minutes=8,execution_plan=execution_plan,
            factor_mode=mode,trace_path=trace_path,
        )
        assert result['factor_actors']==1 and result['factor_plan_nodes']==2
        assert result['strategy_publications']==[32,32]
        assert result['rank_passes']==32  # one cross-section per event, not strategy
        assert result['python_factor_bar_callbacks']==0
        assert result['bars']==64 and result['orders']>=2
        assert result['factor_precompute_passes']==(1 if mode=='precomputed' else 0)
        assert result['strategy_output_slots']=={
            'Group-1':{'signal':0},'Group-2':{'signal':0},
        }
        fills=pd.read_csv(report_dir/'fills.csv').drop(columns=['event_id'])
        assert set(fills['strategy_id']) == {'Group-1', 'Group-2'}
        assert set(zip(fills['strategy_id'], fills['instrument_id'])) == {
            ('Group-1', 'T2403.CFFEX'), ('Group-2', 'TL2406.CFFEX'),
        }
        outcomes[mode]=(result,trace_path.read_text(encoding='utf-8'),fills)

    incremental,precomputed=outcomes['incremental'],outcomes['precomputed']
    assert incremental[1]==precomputed[1]
    pd.testing.assert_frame_equal(
        incremental[2].reset_index(drop=True),
        precomputed[2].reset_index(drop=True),
    )


def test_real_consumers_cannot_trade_outside_their_frozen_product_scope(tmp_path):
    from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
    import pandas as pd
    require_nautilus()
    for p in ('T','TL'):(tmp_path/p).mkdir()
    inputs={'T':_real_catalog(tmp_path/'T',code='T',month='2403'),
            'TL':_real_catalog(tmp_path/'TL',code='TL',month='2406')}
    strategies=[dict(strategy_id=f'Scope-{i}',factor_bindings={'signal':CLOSE},
        factor_refs={'signal':'factor:v2:'+'a'*43},family=ThresholdState(1,0),products=[p])
        for i,p in enumerate(('T','TL'))]
    execution_plan=_sizing_execution_plan(10_000_000, ('Scope-0','Scope-1'))
    result=run_strategy_families_replay(inputs=inputs,strategies=strategies,output_dir=tmp_path/'reports',max_bars=8,execution_plan=execution_plan)
    assert result['strategy_publications']==[8,8] and result['orders']>=2
    fills=pd.read_csv(tmp_path/'reports/fills.csv')
    assert set(fills['strategy_id']) == {'Scope-0', 'Scope-1'}
    assert set(fills['instrument_id']) == {'T2403.CFFEX', 'TL2406.CFFEX'}
    assert set(zip(fills['strategy_id'], fills['instrument_id'])) == {
        ('Scope-0', 'T2403.CFFEX'), ('Scope-1', 'TL2406.CFFEX'),
    }


def test_conflicting_frozen_factor_ref_rejected_before_loading_inputs(monkeypatch,tmp_path):
    from server.services.nautilus_bridge.replay import strategy as module
    import pytest
    require_nautilus()
    monkeypatch.setattr(module,'_load_input',lambda *a:pytest.fail('must reject before reading'))
    strategies=[dict(strategy_id=f'Strategy-{i}',factor_bindings={'signal':expr},
        factor_refs={'signal':'factor:v2:'+'a'*43},family=ThresholdState(1,0))
        for i,expr in enumerate((CLOSE,CLOSE+1))]
    with pytest.raises(ValueError,match='conflicting expressions'):
        module.run_strategy_families_replay(inputs={'T':None},strategies=strategies,output_dir=tmp_path)


def test_real_cross_factor_uses_each_strategy_universe(tmp_path):
    import pandas as pd
    from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
    require_nautilus()
    for p in ('T','TL'):(tmp_path/p).mkdir()
    inputs={'T':_real_catalog(tmp_path/'T',code='T',month='2403'),
            'TL':_real_catalog(tmp_path/'TL',code='TL',month='2406')}
    expression=CLOSE.cs_rank()
    strategies=[dict(strategy_id=f'Cross-{i}',products=[p],factor_bindings={'signal':expression},
        factor_refs={'signal':'factor:v2:'+'a'*43},family=ThresholdState(.25,0))
        for i,p in enumerate(('T','TL'))]
    execution_plan=_sizing_execution_plan(10_000_000, ('Cross-0','Cross-1'))
    result=run_strategy_families_replay(inputs=inputs,strategies=strategies,output_dir=tmp_path/'reports',max_bars=8,inspect_outputs=True,execution_plan=execution_plan)
    assert result['orders']>=2  # both singleton ranks are .5; a global rank would trade only one
    fills=pd.read_csv(tmp_path/'reports'/'fills.csv')
    assert set(zip(fills['strategy_id'], fills['instrument_id'])) == {
        ('Cross-0', 'T2403.CFFEX'), ('Cross-1', 'TL2406.CFFEX'),
    }
    assert result['strategy_output_slots']=={'Cross-0':{'signal':0},'Cross-1':{'signal':1}}
    import numpy as np
    np.testing.assert_equal(result['latest_outputs']['Cross-0']['signal'][2],[.5,np.nan])
    np.testing.assert_equal(result['latest_outputs']['Cross-1']['signal'][2],[np.nan,.5])


@pytest.mark.parametrize("strategies, message", [
    ([dict(strategy_id="Empty-000", products=[])], "must not be empty"),
    ([dict(strategy_id="Alias"), dict(strategy_id="Alias-000")], "normalization"),
])
def test_invalid_consumer_scope_or_identity_fails_before_catalog_read(monkeypatch,tmp_path,strategies,message):
    from server.services.nautilus_bridge.replay import strategy as module
    require_nautilus()
    monkeypatch.setattr(module,"_load_input",lambda *a:pytest.fail("must validate before loading"))
    values=[dict(factor_bindings={"signal":CLOSE},factor_refs={"signal":"factor:v2:"+"a"*43},
                 family=ThresholdState(1,0),**strategy) for strategy in strategies]
    with pytest.raises(ValueError,match=message):
        module.run_strategy_families_replay(inputs={"T":None},strategies=values,output_dir=tmp_path)


def test_group_and_threshold_with_same_suffix_have_traceable_unique_runtime_ids(tmp_path):
    import pandas as pd
    from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
    require_nautilus()
    for p in ('T','TL'):(tmp_path/p).mkdir()
    inputs={'T':_real_catalog(tmp_path/'T',code='T',month='2403'),
            'TL':_real_catalog(tmp_path/'TL',code='TL',month='2406')}
    specs=[dict(strategy_id=name,family=family,factor_bindings={'signal':CLOSE},
                factor_refs={'signal':'factor:v2:'+'a'*43}) for name,family in
           [('Group-1',CrossSectionalGroup(2,1)),('Group-2',CrossSectionalGroup(2,2)),('Threshold-1',ThresholdState(1,0))]]
    execution_plan=_sizing_execution_plan(10_000_000, ('Group-1','Group-2','Threshold-1'))
    result=run_strategy_families_replay(inputs=inputs,strategies=specs,output_dir=tmp_path/'reports',max_bars=8,execution_plan=execution_plan)
    assert result['factor_actors']==1 and result['factor_plan_nodes']==1
    assert result['strategy_publications']==[8,8,8] and result['orders']>=4
    fills=pd.read_csv(tmp_path/'reports'/'fills.csv')
    assert {'Group-1', 'Group-2', 'Threshold-1-factor2'} <= set(fills['strategy_id'])
    mapping=result['strategy_runtime_ids']
    assert mapping=={'Group-1':'Group-1','Group-2':'Group-2','Threshold-1':'Threshold-1-factor2'}
    assert len({name.rsplit('-',1)[-1] for name in mapping.values()})==3


def test_hedging_target_reversals_close_existing_native_position(tmp_path):
    """A reversing target must not accumulate offsetting HEDGING positions."""
    import pandas as pd
    require_nautilus()
    age=bar_since(CLOSE>0,scope=scope_bars(4),select='farthest')
    from alpha.factor import ConstExpr
    signal=ConstExpr(-1).where(age<2,1)
    output=tmp_path/'reports'
    from server.services.nautilus_bridge.replay.strategy import run_strategy_families_replay
    strategies=[dict(strategy_id=f'Reverse-{i}',factor_bindings={'signal':signal},
        factor_refs={'signal':'factor:v2:'+'a'*43},family=ThresholdState(entry=1,exit=0)) for i in (1,2)]
    execution_plan=_sizing_execution_plan(10_000_000, ('Reverse-1','Reverse-2'))
    result=run_strategy_families_replay(inputs={'T':_real_catalog(tmp_path,count=32)},
        strategies=strategies,output_dir=output,max_bars=32,batch_minutes=8,execution_plan=execution_plan)
    positions=pd.read_csv(output/'positions.csv')
    assert result['orders']>=10
    assert positions['ts_closed'].notna().sum()>=10
    open_positions=positions.loc[positions['ts_closed'].isna()]
    assert len(open_positions)==2
    open_quantities=open_positions['quantity'].astype(float).tolist()
    assert all(abs(quantity)>0 for quantity in open_quantities)
    assert open_quantities[0]*open_quantities[1]>0
