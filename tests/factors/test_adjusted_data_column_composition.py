from __future__ import annotations

import pytest

from tools.data.types import DataColumn, DataColumnRef, DataFreq
from alpha.factor import ContinuousAdjustmentExpr, ContinuousAdjustmentOperator
from tools.factors import FactorFamily
from tools.factors.adapters.alpha.authoring import (
    ColumnRef,
    ConstExpr,
    ParamRef,
    adjust_column,
)
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.evaluation.alpha_batch_plan import unsupported_alpha_plan_nodes
from tools.factors.evaluation.column_inputs import evaluate_column_input
from tools.parameters import DataColumnParam
from tools.parameters.DataColumnParam import data_column_parameter_manifest
from traderesearch_data.nautilus import ContinuousAdjustmentPolicy


@pytest.mark.parametrize(
    ("adjusted", "raw"),
    [
        (DataColumn.OPEN_ADJUSTED, DataColumn.OPEN),
        (DataColumn.HIGH_ADJUSTED, DataColumn.HIGH),
        (DataColumn.LOW_ADJUSTED, DataColumn.LOW),
        (DataColumn.CLOSE_ADJUSTED, DataColumn.CLOSE),
    ],
)
def test_native_adjusted_columns_keep_identity_and_expand_to_shared_parameters(
    adjusted: DataColumn,
    raw: DataColumn,
) -> None:
    reference = ColumnRef(adjusted)

    assert reference.column is adjusted
    assert reference._get_alias() == adjusted.value
    assert not reference.is_leaf_ref
    assert {param.alias for param in reference.ordered_param_deps} == {
        "ContinuousAdjustmentDirection",
        "ContinuousAdjustmentNumerator",
        "ContinuousAdjustmentDenominator",
        "BundleAdjustedDataColumn",
        "ReuseBundleAdjustedData",
    }
    assert reference.required_columns == {
        raw.name, raw.value, DataColumn.CLOSE.name, DataColumn.CLOSE.value,
    }

    resolved = reference.resolve()
    assert isinstance(resolved, ContinuousAdjustmentExpr)
    assert isinstance(resolved.operand, ColumnRef)
    assert resolved.operand.column is raw
    assert resolved.direction == "forward"
    assert resolved.ratio_numerator.column is DataColumn.CLOSE
    assert resolved.ratio_denominator.column is DataColumn.CLOSE
    assert resolved.policy == resolved.operator.manifest()
    assert resolved.operator.manifest() == {
        **ContinuousAdjustmentPolicy.default().manifest(),
        "reuse_source_data": False,
    }
    assert isinstance(resolved.operator, ContinuousAdjustmentOperator)
    assert resolved.operator.nautilus_mode() == "BACKWARD_RATIO"


def test_native_adjusted_column_parameters_change_frozen_adjustment_semantics() -> None:
    reference = ColumnRef(DataColumn.CLOSE_ADJUSTED)
    resolved = reference.resolve(param_values={
        "ContinuousAdjustmentDirection": "backward",
        "ContinuousAdjustmentNumerator": ColumnRef(DataColumn.VWAP),
        "ContinuousAdjustmentDenominator": ColumnRef(DataColumn.VWAP),
    })

    assert isinstance(resolved, ContinuousAdjustmentExpr)
    assert dict(resolved.policy)["direction"] == "backward"
    assert dict(resolved.policy)["anchor"] == "first_contract"
    assert dict(resolved.policy)["price_basis"] == "previous_trading_day_vwap"
    assert dict(resolved.policy)["ratio_numerator"] == "previous_active_contract_end_vwap"
    assert dict(resolved.policy)["ratio_denominator"] == "new_contract_previous_trading_day_vwap"
    assert resolved.semantic_fingerprint() != reference.resolve().semantic_fingerprint()
    assert resolved.operator.nautilus_mode() == "FORWARD_RATIO"


def test_native_adjustment_freezes_distinct_numerator_and_denominator_columns():
    resolved = ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve(param_values={
        "ContinuousAdjustmentNumerator": ColumnRef(DataColumn.CLOSE),
        "ContinuousAdjustmentDenominator": ColumnRef(DataColumn.VWAP),
    })

    policy = dict(resolved.policy)
    assert policy["price_basis"] == (
        "previous_active_contract_end_close_over_"
        "new_contract_previous_trading_day_vwap"
    )
    assert policy["ratio_numerator"] == "previous_active_contract_end_close"
    assert policy["ratio_denominator"] == "new_contract_previous_trading_day_vwap"


def test_alpha_adjustment_operator_freezes_typed_ratio_input_identity():
    import json

    reference = DataColumnRef(
        column_key="vwap", factor_name_token="VW", value_type="float64",
        authority="manager-a", bundle_id="Local", bundle_version="1",
        bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesMIN1", installation_ref="install-a",
        node_id="node-a",
        product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
        series_ref="Product/Futures/ContinuousSeries/_products/T.CFE::raw",
        source_column="VWAP", native_column="VWAP",
        adjustment={
            "state": "raw", "method": "none", "direction": "none",
            "price_basis": "raw_close", "anchor": "none",
        },
    )
    expression = ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve(param_values={
        "ContinuousAdjustmentNumerator": ColumnRef(reference),
        "ContinuousAdjustmentDenominator": ColumnRef(DataColumn.VWAP),
    })

    policy = dict(expression.policy)
    assert policy["ratio_numerator"] == "previous_active_contract_end_vwap"
    assert policy["ratio_denominator"] == "new_contract_previous_trading_day_vwap"
    assert json.loads(policy["ratio_numerator_source_ref"]) == reference.manifest()
    assert "ratio_denominator_source_ref" not in policy


def test_alpha_adjustment_uses_bundle_column_key_when_native_field_is_shared():
    def expression(column_key: str):
        reference = DataColumnRef(
            column_key=column_key, factor_name_token="VW", value_type="float64",
            authority="manager-a", bundle_id="Local", bundle_version="1",
            bundle_fingerprint="sha256:" + "a" * 64,
            member_id="LocalCNFuturesMIN1", installation_ref="install-a",
            node_id="node-a",
            product_ref="Product/Futures/ContinuousSeries/_products/T.CFE",
            series_ref="Product/Futures/ContinuousSeries/_products/T.CFE::raw",
            source_column="VWAP_AUCTION", native_column="VWAP",
            adjustment={
                "state": "raw", "method": "none", "direction": "none",
                "price_basis": "raw_close", "anchor": "none",
            },
        )
        return ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve(param_values={
            "ContinuousAdjustmentNumerator": ColumnRef(reference),
            "ContinuousAdjustmentDenominator": ColumnRef(DataColumn.VWAP),
        })

    first = expression("vwap_auction")
    second = expression("vwap_settlement")
    first_policy = dict(first.policy)
    second_policy = dict(second.policy)

    assert first_policy["ratio_numerator"] == (
        "previous_active_contract_end_bundle:vwap_auction"
    )
    assert second_policy["ratio_numerator"] == (
        "previous_active_contract_end_bundle:vwap_settlement"
    )
    assert first_policy["ratio_numerator_source_ref"] != (
        second_policy["ratio_numerator_source_ref"]
    )


def test_alpha_adjustment_operator_maps_generate_main_and_causal_directions() -> None:
    generated = ContinuousAdjustmentOperator.from_value(
        ContinuousAdjustmentPolicy.default().manifest(),
    )
    causal = ContinuousAdjustmentOperator.from_value(
        ContinuousAdjustmentPolicy.causal().manifest(),
    )

    # GenerateMain calls its latest-contract/front adjustment "forward";
    # Nautilus names the same historical-side transform BackwardRatio.
    assert generated.nautilus_mode() == "BACKWARD_RATIO"
    assert causal.nautilus_mode() == "FORWARD_RATIO"


def test_native_adjusted_column_rejects_recursive_ratio_input() -> None:
    with pytest.raises(ValueError, match="ratio inputs cannot contain another"):
        ColumnRef(DataColumn.CLOSE_ADJUSTED).resolve(param_values={
            "ContinuousAdjustmentNumerator": ColumnRef(DataColumn.CLOSE_ADJUSTED),
        })


def test_native_adjusted_column_never_falls_back_to_python_adjustment() -> None:
    reference = ColumnRef(DataColumn.CLOSE_ADJUSTED)
    context = EvaluateContext(products=(), freq=DataFreq.MIN1)
    expression = reference.resolve()

    with pytest.raises(RuntimeError, match="resolve it to its adjustment operator"):
        evaluate_column_input(reference, context)
    assert unsupported_alpha_plan_nodes(expression, context) == (
        "Alpha batch plan cannot execute this adjustment expression; "
        "use the Alpha/Nautilus plan or an exact precomputed backtest column",
    )


def test_data_column_parameter_expands_native_adjusted_identity_on_resolution() -> None:
    parameter = DataColumnParam("Price", default_value=DataColumn.OPEN_ADJUSTED)
    reference = ParamRef(parameter)

    assert {item.alias for item in reference.ordered_param_deps} == {
        "Price",
        "ContinuousAdjustmentDirection",
        "ContinuousAdjustmentNumerator",
        "ContinuousAdjustmentDenominator",
        "BundleAdjustedDataColumn",
        "ReuseBundleAdjustedData",
    }
    resolved = reference.resolve(param_values={
        "ContinuousAdjustmentDirection": "backward",
    })

    assert isinstance(resolved, ContinuousAdjustmentExpr)
    assert resolved.operand.column is DataColumn.OPEN
    assert dict(resolved.policy)["direction"] == "backward"


def test_factor_family_registers_and_freezes_native_adjustment_parameters() -> None:
    class AdjustedCloseFamily(FactorFamily):
        @staticmethod
        def factor_expr():
            return ColumnRef(DataColumn.CLOSE_ADJUSTED)

    family = AdjustedCloseFamily()
    adjustment_params = {
        "ContinuousAdjustmentDirection",
        "ContinuousAdjustmentNumerator",
        "ContinuousAdjustmentDenominator",
        "BundleAdjustedDataColumn",
        "ReuseBundleAdjustedData",
    }
    assert adjustment_params.issubset({param.alias for param in family.params})

    factor = family.get_factor(
        ContinuousAdjustmentDirection="backward",
        ContinuousAdjustmentNumerator=ColumnRef(DataColumn.VWAP),
        ContinuousAdjustmentDenominator=ColumnRef(DataColumn.VWAP),
    )
    adjustment = factor._source_expr
    assert isinstance(adjustment, ContinuousAdjustmentExpr)
    assert dict(adjustment.policy)["direction"] == "backward"
    assert dict(adjustment.policy)["price_basis"] == "previous_trading_day_vwap"


def test_nested_adjustment_inputs_round_trip_through_data_column_parameter_storage() -> None:
    defaults = ColumnRef(DataColumn.CLOSE_ADJUSTED)._operands[1:]
    expression = adjust_column(
        ColumnRef(DataColumn.CLOSE),
        ContinuousAdjustmentPolicy.default(),
        direction=defaults[0],
        ratio_numerator=defaults[1],
        ratio_denominator=defaults[2],
    )
    parameter = DataColumnParam("Nested", default_value=expression)
    stored = DataColumnParam(
        "NestedRestored",
        default_value=data_column_parameter_manifest(parameter.default_value),
    ).default_value

    assert isinstance(stored, ContinuousAdjustmentExpr)
    assert stored._structural_key() == expression._structural_key()


def test_alpha_adjustment_with_vendor_parameters_round_trips_in_data_column_param():
    from alpha.factor import (
        ColumnRef as AlphaColumnRef, ContinuousAdjustmentOperator,
        ParamRef as AlphaParamRef, TypeParam,
        adjust_column as alpha_adjust_column,
    )

    expression = alpha_adjust_column(
        AlphaColumnRef(DataColumn.CLOSE), ContinuousAdjustmentOperator(),
        direction=AlphaParamRef(TypeParam("Direction", "backward", str)),
        ratio_numerator=AlphaColumnRef(DataColumn.VWAP),
        ratio_denominator=AlphaColumnRef(DataColumn.CLOSE),
    )
    restored = DataColumnParam(
        "RestoredAlphaAdjustment",
        default_value=data_column_parameter_manifest(expression),
    ).default_value.resolve()

    assert isinstance(restored, ContinuousAdjustmentExpr)
    assert restored.operator.direction == "backward"
    assert restored.operator.ratio_numerator == "previous_active_contract_end_vwap"
    assert restored.operator.ratio_denominator == "new_contract_previous_trading_day_close"
