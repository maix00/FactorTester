from __future__ import annotations


from tools.data.types import DataColumn, DataFreq
from tools.data.types import DataColumnRef
from tools.factors.adapters.alpha.columns import CLOSE_RAW
from tools.factors.authoring import (
    ColumnRef,
    adjust_column,
)
from tools.factors.adapters.alpha.planning.incremental import (
    shared_factor_plan_spec,
)


def _adjusted_close_expression():
    adjustment = ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve()
    return adjustment.rolling(3).mean(), dict(adjustment.policy)


def test_adjusted_bar_defaults_to_alpha_operator_and_native_replay_stream():
    expression, policy = _adjusted_close_expression()
    plan, _ = shared_factor_plan_spec(
        {"close": expression}, ("T",), source_freq=DataFreq.MIN1,
        factor_mode="precomputed",
    )

    assert plan["columns"] == ["CLOSE"]
    assert plan["adjustment_operators"] == [policy]


def test_adjusted_alpha_rolling_compiles_through_native_bridge_plan():
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    expression, policy = _adjusted_close_expression()
    plan = alpha_plan_spec(
        expression, source_freq=DataFreq.MIN1, products=("T",),
        factor_mode="incremental",
    )

    assert plan is not None
    assert plan["adjustment_operators"] == [policy]
    assert plan["nodes"][-1]["kind"] == "rolling"
    assert plan["columns"] == ["CLOSE"]


def _bundle_column_ref(**overrides):
    values = {
        "column_key": "close_adjusted",
        "factor_name_token": "CA",
        "value_type": "float64",
        "authority": "manager-a",
        "bundle_id": "Local",
        "bundle_version": "1",
        "bundle_fingerprint": "sha256:" + "a" * 64,
        "member_id": "LocalCNFuturesMIN1",
        "installation_ref": "install-a",
        "node_id": "node-a",
        "product_ref": "Product/Futures/ContinuousSeries/T.CFE",
        "series_ref": "Product/Futures/ContinuousSeries/T.CFE::front_adjusted",
        "source_column": "close_price_adjusted",
        "native_column": "CA",
        "adjustment": {"state": "adjusted", "method": "ratio"},
    }
    values.update(overrides)
    return DataColumnRef(**values)


def test_shared_plan_preserves_typed_source_column_identity():
    first = ColumnRef(_bundle_column_ref())
    second = ColumnRef(_bundle_column_ref(
        authority="manager-b", installation_ref="install-b", node_id="node-b",
        bundle_fingerprint="sha256:" + "b" * 64,
    ))

    plan, _ = shared_factor_plan_spec(
        {"first": first, "second": second}, ("Product-A", "Product-B"),
        source_freq=DataFreq.MIN1, factor_mode="precomputed",
    )

    assert plan["columns"] == ["CA", "CA"]
    assert plan["column_refs"] == [
        first.column.manifest(), second.column.manifest(),
    ]
    assert [node["index"] for node in plan["nodes"] if node["kind"] == "column"] == [0, 1]


def test_alpha_vendor_plan_preserves_typed_source_column_identity():
    from alpha.factor import ColumnRef as AlphaColumnRef

    first = AlphaColumnRef(_bundle_column_ref())
    second = AlphaColumnRef(_bundle_column_ref(
        authority="manager-b", installation_ref="install-b", node_id="node-b",
        bundle_fingerprint="sha256:" + "b" * 64,
    ))
    plan, _ = shared_factor_plan_spec(
        {"first": first, "second": second}, ("Product-A", "Product-B"),
        source_freq=DataFreq.MIN1, factor_mode="precomputed",
    )

    assert plan["columns"] == ["CA", "CA"]
    assert plan["column_refs"] == [
        first.column.manifest(), second.column.manifest(),
    ]
    assert [node["index"] for node in plan["nodes"] if node["kind"] == "column"] == [0, 1]


def test_alpha_vendor_adjustment_compiles_to_a_distinct_native_stream():
    from alpha.factor import (
        ColumnRef as AlphaColumnRef, ContinuousAdjustmentOperator,
        adjust_column as alpha_adjust_column,
    )

    expression = alpha_adjust_column(
        AlphaColumnRef(DataColumn.CLOSE), ContinuousAdjustmentOperator(),
    )
    plan, _ = shared_factor_plan_spec(
        {"adjusted_close": expression}, ("T",),
        source_freq=DataFreq.MIN1, factor_mode="precomputed",
    )

    assert plan["columns"] == ["CLOSE"]
    assert plan["column_streams"] == [0]
    assert plan["adjustment_operators"] == [expression.operator.manifest()]
    assert plan["nodes"][0] == {"kind": "column", "index": 0}


def test_alpha_factor_params_bind_adjustment_direction_and_source_columns():
    import json

    from alpha.factor import (
        ColumnRef as AlphaColumnRef, ContinuousAdjustmentOperator, FactorFamily,
        FactorParam, TypeParam, adjust_column as alpha_adjust_column,
    )

    numerator_ref = _bundle_column_ref(
        column_key="vwap_auction", factor_name_token="VWAP_AUCTION",
        source_column="auction_vwap", native_column="VWAP",
        series_ref="Product/Futures/ContinuousSeries/T.CFE::raw",
        adjustment={
            "state": "raw", "method": "none", "direction": "none",
            "price_basis": "raw", "anchor": "none",
        },
    )
    direction = TypeParam("adjustment_direction", "forward", str)
    numerator = FactorParam("adjustment_numerator", numerator_ref)
    denominator = FactorParam("adjustment_denominator", DataColumn.CLOSE)

    class ParameterizedAdjustment(FactorFamily):
        alias = "ParameterizedAdjustment"

        @staticmethod
        def factor_expr():
            return alpha_adjust_column(
                AlphaColumnRef(DataColumn.CLOSE), ContinuousAdjustmentOperator(),
                direction=direction, ratio_numerator=numerator,
                ratio_denominator=denominator,
            )

    factor = ParameterizedAdjustment.get_factor(values={
        "adjustment_direction": "backward",
    })
    operator = factor.expression.operator
    assert operator.direction == "backward"
    assert operator.ratio_numerator == "previous_active_contract_end_bundle:vwap_auction"
    assert operator.ratio_denominator == "new_contract_previous_trading_day_close"
    assert json.loads(operator.ratio_numerator_source_ref)["node_id"] == "node-a"

    plan, _ = shared_factor_plan_spec(
        {"adjusted_close": factor.expression}, ("T",),
        source_freq=DataFreq.MIN1, factor_mode="incremental",
    )
    assert plan["adjustment_operators"][0]["direction"] == "backward"
    assert plan["adjustment_operators"][0]["ratio_numerator_source_ref"] == (
        operator.ratio_numerator_source_ref
    )
    assert plan["column_streams"] == [0]


def test_opt_in_reuses_bar_only_when_every_signal_policy_is_exact():
    _expression, policy = _adjusted_close_expression()
    bundle_policy = {key: value for key, value in policy.items()
                     if key != "reuse_source_data"}
    source_ref = _bundle_column_ref(adjustment={
        "state": "adjusted", **bundle_policy,
    })
    expression = adjust_column(
        CLOSE_RAW, bundle_policy,
        bundle_adjusted_data=ColumnRef(source_ref), reuse_source_data=True,
    ).rolling(3).mean()
    plan, _ = shared_factor_plan_spec(
        {"close": expression}, ("T", "TL"), source_freq=DataFreq.MIN1,
        factor_mode="precomputed",
    )

    assert plan["columns"] == ["CA"]
    assert plan["adjustment_operators"] == []
    assert plan["column_refs"] == [source_ref.manifest()]
    assert plan["column_reuse_policies"][0]["reuse_source_data"] is True


def test_exact_opt_in_adjusted_bundle_column_executes_in_alpha_rust_batch(monkeypatch):
    import numpy as np
    import pandas as pd

    from tools.factors.adapters.alpha.inputs.timeline import PanelTimeline
    from tools.factors.adapters.alpha.planning.batch import evaluate_alpha_batch_plan
    from tools.factors.adapters.alpha.expression import EvaluateContext

    _expression, policy = _adjusted_close_expression()
    bundle_policy = {key: value for key, value in policy.items()
                     if key != "reuse_source_data"}
    source_ref = _bundle_column_ref(adjustment={
        "state": "adjusted", **bundle_policy,
    })
    values = np.arange(1.0, 9.0)
    index = pd.date_range("2026-01-05 09:31", periods=len(values), freq="min")
    frame = pd.DataFrame({"T": values}, index=index)

    class BundleSource:
        def resolve_data_column_ref(self, requested, *, context):
            assert requested == source_ref
            assert context is not None
            return frame

    timeline = PanelTimeline(
        index=index, products=("T",),
        trading_days=pd.Index(index.normalize()),
        observed_mask=pd.DataFrame({"T": True}, index=index),
        same_session=True,
    )
    context = EvaluateContext(
        products=("T",), freq=DataFreq.MIN1, source=BundleSource(), cache={},
        panel_timeline=timeline,
    )
    expression = adjust_column(
        CLOSE_RAW, bundle_policy,
        bundle_adjusted_data=ColumnRef(source_ref), reuse_source_data=True,
    ).rolling(3).mean()

    outputs = evaluate_alpha_batch_plan([expression], context)

    assert outputs is not None
    expected = frame["T"].rolling(3).mean().to_numpy()
    np.testing.assert_allclose(
        outputs[0]["T"].to_numpy(), expected, equal_nan=True,
    )


def test_opt_in_mismatch_uses_alpha_operator_instead_of_wrong_bundle_column():
    _expression, policy = _adjusted_close_expression()
    bundle_policy = {key: value for key, value in policy.items()
                     if key != "reuse_source_data"}
    mismatched = {
        **bundle_policy, "direction": "backward", "anchor": "first_contract",
    }
    source_ref = _bundle_column_ref(adjustment={"state": "adjusted", **mismatched})
    expression = adjust_column(
        CLOSE_RAW, bundle_policy,
        bundle_adjusted_data=ColumnRef(source_ref), reuse_source_data=True,
    ).rolling(3).mean()

    plan, _ = shared_factor_plan_spec(
        {"close": expression}, ("T", "TL"), source_freq=DataFreq.MIN1,
        factor_mode="precomputed",
    )

    assert plan["columns"] == ["CLOSE"]
    assert plan["column_refs"] == [None]
    assert plan["adjustment_operators"] == [{
        **bundle_policy, "reuse_source_data": False,
    }]


def test_incremental_mode_uses_the_same_alpha_operator_and_native_stream():
    expression, policy = _adjusted_close_expression()

    plan, _ = shared_factor_plan_spec(
        {"close": expression}, ("T",), source_freq=DataFreq.MIN1,
        factor_mode="incremental",
    )

    assert plan["adjustment_operators"] == [policy]


def test_factor_plan_keeps_raw_and_adjusted_versions_of_the_same_bar_field_separate():
    adjustment = ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve()
    plan, _ = shared_factor_plan_spec(
        {"mixed": CLOSE_RAW + adjustment}, ("T",),
        source_freq=DataFreq.MIN1, factor_mode="incremental",
    )

    assert plan["columns"] == ["CLOSE", "CLOSE"]
    assert plan["column_streams"] == [-1, 0]
    assert plan["nodes"][0]["index"] != plan["nodes"][1]["index"]


def test_factor_plan_preserves_multiple_adjustment_policies_as_distinct_inputs():
    forward = ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve()
    backward = ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve(
        param_values={"ContinuousAdjustmentDirection": "backward"},
    )
    plan, _ = shared_factor_plan_spec(
        {"mixed": CLOSE_RAW + forward + backward}, ("T",),
        source_freq=DataFreq.MIN1, factor_mode="precomputed",
    )

    assert len(plan["adjustment_operators"]) == 2
    assert [item["direction"] for item in plan["adjustment_operators"]] == [
        "forward", "backward",
    ]
    assert plan["columns"] == ["CLOSE", "CLOSE", "CLOSE"]
    assert plan["column_streams"] == [-1, 0, 1]
    assert [node["index"] for node in plan["nodes"] if node["kind"] == "column"] == [
        0, 1, 2,
    ]


def test_adjustment_streams_do_not_alias_identical_tokens_from_two_nodes():
    def expression(node: str, fingerprint: str):
        reference = _bundle_column_ref(
            column_key="vwap", factor_name_token="VW", value_type="float64",
            installation_ref=f"install-{node}", node_id=node,
            bundle_fingerprint="sha256:" + fingerprint * 64,
            series_ref="Product/Futures/ContinuousSeries/T.CFE::raw",
            source_column="VWAP", native_column="VWAP",
            adjustment={
                "state": "raw", "method": "none", "direction": "none",
                "price_basis": "raw_close", "anchor": "none",
            },
        )
        return ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve(param_values={
            "ContinuousAdjustmentNumerator": ColumnRef(reference),
            "ContinuousAdjustmentDenominator": ColumnRef(DataColumn.VWAP),
        })

    first = expression("node-a", "a")
    second = expression("node-b", "b")
    plan, _ = shared_factor_plan_spec(
        {"first": first, "second": second}, ("T",),
        source_freq=DataFreq.MIN1, factor_mode="incremental",
    )

    assert len(plan["adjustment_operators"]) == 2
    assert plan["adjustment_operators"][0]["ratio_numerator_source_ref"] != (
        plan["adjustment_operators"][1]["ratio_numerator_source_ref"]
    )
    assert plan["column_streams"] == [0, 1]


def test_alpha_rust_adjustment_input_plan_supports_constant_factor_inputs():
    import numpy as np
    from alpha.factor.operators.adjustment import evaluate_adjustment_factor_plan

    plan = {
        "columns": [], "nodes": [{"kind": "const", "value": 2.5}],
        "outputs": [0], "boundaries": [],
    }
    result = evaluate_adjustment_factor_plan(
        plan, np.asarray([1], dtype=np.int64),
        np.empty((1, 0), dtype=np.float64),
    )

    assert result == 2.5


def test_reuse_rejects_a_different_ratio_source_even_when_column_names_match():
    import json

    from alpha.factor import bundle_adjustment_policy_matches

    _, actual = _adjusted_close_expression()
    actual["ratio_numerator_source_ref"] = json.dumps(
        _bundle_column_ref(node_id="node-a").manifest(), sort_keys=True,
    )
    expected = {
        **actual,
        "ratio_numerator_source_ref": json.dumps(
            _bundle_column_ref(node_id="node-b").manifest(), sort_keys=True,
        ),
    }
    source_ref = _bundle_column_ref(adjustment={
        "state": "adjusted",
        **{key: value for key, value in actual.items() if key != "reuse_source_data"},
    })
    assert bundle_adjustment_policy_matches(actual, source_ref)
    assert not bundle_adjustment_policy_matches(expected, source_ref)
    assert not bundle_adjustment_policy_matches(
        {key: value for key, value in actual.items() if key != "ratio_numerator_source_ref"},
        source_ref,
    )
