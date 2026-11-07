from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from tools.data.types import DataColumn, DataColumnRef, DataFreq
from tools.factors.expr import ColumnAdjustmentExpr, ColumnRef, ParamRef, adjust_column
from tools.factors.expr.core import EvaluateContext
from tools.factors.evaluation.rust_batch_plan import evaluate_rust_plan, unsupported_plan_nodes
from tools.parameters import DataColumnParam


def _column_ref(**overrides) -> DataColumnRef:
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
        "series_ref": "Product/Futures/ContinuousSeries/T.CFE::primary_causal_back_adjusted",
        "source_column": "close_price_adjusted",
        "adjustment": {
            "state": "adjusted",
            "method": "ratio",
            "direction": "backward",
            "price_basis": "previous_trading_day_close",
            "anchor": "first_contract",
            "ratio_numerator": "previous_active_contract_end_close",
            "ratio_denominator": "new_contract_previous_trading_day_close",
            "provenance": "sources/LocalCNFutures/scripts/generate_main.py",
        },
    }
    values.update(overrides)
    return DataColumnRef(**values)


def test_typed_data_column_round_trip_retains_source_series_and_policy():
    ref = _column_ref()
    restored = DataColumnRef.from_value(ref.manifest())

    assert restored == ref
    assert restored.name == "close_price_adjusted"
    assert restored.value == "CA"
    assert restored.adjustment == (
        ("anchor", "first_contract"),
        ("direction", "backward"),
        ("method", "ratio"),
        ("price_basis", "previous_trading_day_close"),
        ("provenance", "sources/LocalCNFutures/scripts/generate_main.py"),
        ("ratio_denominator", "new_contract_previous_trading_day_close"),
        ("ratio_numerator", "previous_active_contract_end_close"),
        ("state", "adjusted"),
    )


def test_same_display_token_from_different_nodes_does_not_collapse_expr_identity():
    first = ColumnRef(_column_ref())
    second = ColumnRef(_column_ref(
        authority="manager-b", installation_ref="install-b", node_id="node-b",
    ))

    assert first.column.value == second.column.value == "CA"
    assert first._structural_key() != second._structural_key()
    assert first.rolling_mean(2)._structural_key() != second.rolling_mean(2)._structural_key()


def test_data_column_parameter_accepts_legacy_enum_and_source_bound_ref():
    native = DataColumnParam("Native", default_value=DataColumn.CLOSE)
    bundle = DataColumnParam("Bundle", default_value=_column_ref())

    assert isinstance(ParamRef(native).resolve().column, DataColumn)
    resolved = ParamRef(bundle).resolve()
    assert isinstance(resolved, ColumnRef)
    assert resolved.column == _column_ref()
    assert bundle.get_value_alias(bundle.default_value) == "CA"


def test_source_bound_column_fails_closed_in_legacy_evaluator_and_rust_plan():
    expression = ColumnRef(_column_ref()).rolling_mean(2)

    with pytest.raises(ValueError, match="source-bound Bundle DataColumnRef"):
        ColumnRef(_column_ref())._evaluate(SimpleNamespace())
    assert "source-bound Bundle DataColumnRef" in unsupported_plan_nodes(expression)


def test_adjustment_operator_stays_nested_when_used_as_a_column_parameter():
    policy = {
        "method": "ratio",
        "direction": "backward",
        "price_basis": "settlement_price",
        "anchor": "first_contract",
    }
    nested = adjust_column(ColumnRef(_column_ref()), policy)
    parameter = DataColumnParam("NestedColumn", default_value=nested)
    resolved = ParamRef(parameter).resolve()

    assert isinstance(resolved, ColumnAdjustmentExpr)
    assert isinstance(resolved.operands[0], ColumnRef)
    assert resolved.operands[0].column == _column_ref()
    assert resolved._structural_key() != adjust_column(
        ColumnRef(_column_ref()), {**policy, "price_basis": "vwap"},
    )._structural_key()
    assert any(
        "ColumnAdjustmentExpr" in blocker
        for blocker in unsupported_plan_nodes(resolved)
    )
    with pytest.raises(ValueError, match="requires a Rust factor-plan operator"):
        resolved._evaluate(SimpleNamespace(source=None))


def test_rust_plan_resolves_exact_bundle_column_as_an_input_frame():
    ref = _column_ref()
    values = np.arange(1.0, 9.0)
    calls = []

    class Source:
        def resolve_data_column_ref(self, requested, *, context):
            calls.append((requested, context.products))
            return pd.DataFrame({"A": values})

    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1, source=Source(), cache={}, preloaded={},
    )
    expression = ColumnRef(ref).rolling(3).semantics(min_periods=1).mean()

    assert unsupported_plan_nodes(expression) == ("source-bound Bundle DataColumnRef",)
    assert unsupported_plan_nodes(expression, ctx) == ()
    result = expression.evaluate(ctx=ctx)
    assert calls == [(ref, ("A",))]
    np.testing.assert_allclose(
        result["A"].to_numpy(), pd.Series(values).rolling(3, min_periods=1).mean(),
    )


def test_backtest_does_not_reuse_adjusted_bundle_column_by_default():
    ref = _column_ref()
    expression = adjust_column(ColumnRef(DataColumn.CLOSE), {
        "method": "ratio",
        "direction": "backward",
        "price_basis": "previous_trading_day_close",
        "anchor": "first_contract",
    }, bundle_adjusted_data=ColumnRef(ref)).rolling(3).mean()
    context = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1, source=SimpleNamespace(
            resolve_data_column_ref=lambda *_args, **_kwargs: pd.DataFrame({"A": [1.0]}),
        ), cache={}, preloaded={},
    )

    assert unsupported_plan_nodes(expression, context) == (
        "ColumnAdjustmentExpr requires a Rust adjustment operator",
    )


def test_backtest_reuses_adjusted_bundle_column_only_for_exact_policy_when_enabled():
    ref = _column_ref()
    values = np.arange(1.0, 9.0)
    calls = []

    class Source:
        def resolve_data_column_ref(self, requested, *, context):
            calls.append((requested, context.products))
            return pd.DataFrame({"A": values})

        def apply_column_adjustment(self, *_args, **_kwargs):
            pytest.fail("matched precomputed adjustment should be imported directly")

    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1, source=Source(), cache={}, preloaded={},
    )
    exact_policy = {
        "method": "ratio",
        "direction": "backward",
        "price_basis": "previous_trading_day_close",
        "anchor": "first_contract",
            "ratio_numerator": "previous_active_contract_end_close",
            "ratio_denominator": "new_contract_previous_trading_day_close",
            "provenance": "sources/LocalCNFutures/scripts/generate_main.py",
    }
    expression = adjust_column(
        ColumnRef(DataColumn.CLOSE), exact_policy,
        bundle_adjusted_data=ColumnRef(ref), reuse_source_data=True,
    ).rolling(3).semantics(min_periods=1).mean()

    assert unsupported_plan_nodes(expression, ctx) == ()
    result = expression.evaluate(ctx=ctx)
    assert calls == [(ref, ("A",))]
    np.testing.assert_allclose(
        result["A"].to_numpy(), pd.Series(values).rolling(3, min_periods=1).mean(),
    )


def test_generate_main_default_matches_source_metadata_including_ratio_selectors():
    from traderesearch_data.nautilus import ContinuousAdjustmentPolicy

    ref = _column_ref(adjustment={
        "state": "adjusted",
        "method": "ratio",
        "direction": "forward",
        "price_basis": "previous_trading_day_close",
        "anchor": "latest_contract",
        "ratio_numerator": "previous_active_contract_end_close",
        "ratio_denominator": "new_contract_previous_trading_day_close",
        "provenance": "sources/LocalCNFutures/scripts/generate_main.py",
    })
    expression = adjust_column(
        ColumnRef(DataColumn.CLOSE), ContinuousAdjustmentPolicy.default(),
        bundle_adjusted_data=ColumnRef(ref), reuse_source_data=True,
    ).rolling(2).mean()
    context = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1,
        source=SimpleNamespace(
            resolve_data_column_ref=lambda *_args, **_kwargs: pd.DataFrame({
                "A": [1.0, 2.0],
            }),
        ),
        cache={}, preloaded={},
    )

    assert unsupported_plan_nodes(expression, context) == ()
    assert evaluate_rust_plan([expression], context) is not None

    wrong_policy = ContinuousAdjustmentPolicy.causal()
    mismatched = adjust_column(
        ColumnRef(DataColumn.CLOSE), wrong_policy,
        bundle_adjusted_data=ColumnRef(ref), reuse_source_data=True,
    ).rolling(2).mean()
    assert unsupported_plan_nodes(mismatched, context) == (
        "ColumnAdjustmentExpr requires a Rust adjustment operator",
    )


def test_source_bound_factor_never_falls_back_to_python_math(monkeypatch):
    from tools.factors.evaluation import rust_batch_plan as rust_plan

    expression = ColumnRef(_column_ref()).rolling(3).mean()
    monkeypatch.setattr(rust_plan, "try_evaluate_rust_plan", lambda *_args: None)
    monkeypatch.setattr(
        type(expression), "_evaluate",
        lambda *_args: pytest.fail("source-bound factor fell back to Python math"),
    )
    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1, source=SimpleNamespace(),
        cache={}, preloaded={},
    )

    with pytest.raises(RuntimeError, match="no Alpha Rust execution plan"):
        expression.evaluate(ctx=ctx)


def test_legacy_batch_preload_does_not_guess_bundle_column_source():
    from tools.factors.evaluation.batch import _preload

    factor = SimpleNamespace(_expr=ColumnRef(_column_ref()))
    assert _preload(
        [factor], ("A",), DataFreq.MIN1, None, None, None,
    ) == {}


def test_nested_adjustment_is_not_evaluated_by_a_python_source_adapter():
    ref = _column_ref()
    policy = {
        "method": "ratio",
        "direction": "backward",
        "price_basis": "settlement_price",
        "anchor": "first_contract",
    }
    calls = []

    class Source:
        def apply_column_adjustment(self, operand, *, policy, context):
            calls.append((operand, policy, context.products))

    nested = adjust_column(ColumnRef(ref), policy)
    expression = nested.rolling(3).mean()
    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1, source=Source(), cache={}, preloaded={},
    )

    assert unsupported_plan_nodes(expression) == (
        "ColumnAdjustmentExpr requires a Rust adjustment operator",
    )
    assert unsupported_plan_nodes(expression, ctx) == (
        "ColumnAdjustmentExpr requires a Rust adjustment operator",
    )
    assert evaluate_rust_plan([expression], ctx) is None
    assert calls == []


@pytest.mark.parametrize("mode", ["paper", "live"])
def test_paper_and_live_reject_precomputed_adjusted_columns(mode):
    ref = _column_ref()
    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1,
        source=SimpleNamespace(resolve_data_column_ref=lambda *_args, **_kwargs: pd.DataFrame({"A": [1.0]})),
        cache={}, preloaded={}, execution_mode=mode,
    )

    with pytest.raises(ValueError, match="cannot be used for"):
        ColumnRef(ref)._evaluate(ctx)
    with pytest.raises(ValueError, match="precomputed adjusted column"):
        ColumnRef(DataColumn.CLOSE_ADJUSTED)._evaluate(ctx)

    expression = adjust_column(
        ColumnRef(ref), {
            "method": "ratio",
            "direction": "backward",
            "price_basis": "previous_trading_day_close",
            "anchor": "first_contract",
        },
    ).rolling(2).mean()
    assert unsupported_plan_nodes(expression, ctx) == (
        "precomputed adjusted Bundle columns are backtest-only; "
        "real-time adjustment requires a Rust adjustment operator",
    )

    with pytest.raises(RuntimeError, match="historical batch API"):
        expression.evaluate(ctx=ctx)
    with pytest.raises(RuntimeError, match="historical batch computations"):
        evaluate_rust_plan([expression], ctx)


@pytest.mark.parametrize("mode", ["paper", "live"])
def test_incremental_realtime_mode_rejects_precomputed_adjustment_and_unwired_bundle(mode):
    from tools.factors.expr.streaming.incremental import (
        UnsupportedStreamingFactor, compile_incremental_factor,
    )

    adjusted = ColumnRef(_column_ref()).rolling(2).mean()
    with pytest.raises(UnsupportedStreamingFactor, match="precomputed.*backtest-only"):
        compile_incremental_factor(
            "adjusted", adjusted, ("A",), execution_mode=mode,
        )

    raw_ref = _column_ref(adjustment={
        "state": "raw", "method": "none", "direction": "none",
        "price_basis": "raw_close", "anchor": "none",
    })
    nested = adjust_column(
        ColumnRef(raw_ref), {
            "method": "ratio", "direction": "backward",
            "price_basis": "previous_trading_day_close",
            "anchor": "first_contract",
        },
    ).rolling(2).mean()
    with pytest.raises(UnsupportedStreamingFactor, match="raw Bundle columns are not yet bound"):
        compile_incremental_factor(
            "nested", nested, ("A",), execution_mode=mode,
        )


def test_bundle_column_adapter_must_return_every_requested_product():
    class Source:
        def resolve_data_column_ref(self, _ref, *, context):
            return pd.DataFrame({"B": [1.0, 2.0]})

    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1, source=Source(), cache={}, preloaded={},
    )
    with pytest.raises(ValueError, match="omitted requested products: A"):
        ColumnRef(_column_ref())._evaluate(ctx)
