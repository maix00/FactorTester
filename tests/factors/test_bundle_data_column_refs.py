from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from tools.data.types import DataColumn, DataColumnRef, DataFreq
from alpha.factor import ContinuousAdjustmentExpr
from tools.factors.authoring import (
    ColumnRef,
    ParamRef,
    adjust_column,
)
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.planning.batch import unsupported_alpha_plan_nodes
from tools.factors.adapters.alpha.inputs.columns import evaluate_column_input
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
    assert first._get_alias() == second._get_alias() == "CA"
    assert first._structural_key() != second._structural_key()
    assert first.rolling(2).mean()._structural_key() != second.rolling(2).mean()._structural_key()


def test_data_column_parameter_accepts_legacy_enum_and_source_bound_ref():
    native = DataColumnParam("Native", default_value=DataColumn.CLOSE)
    bundle = DataColumnParam("Bundle", default_value=_column_ref())

    assert isinstance(ParamRef(native).resolve().column, DataColumn)
    resolved = ParamRef(bundle).resolve()
    assert isinstance(resolved, ColumnRef)
    assert resolved.column == _column_ref()
    assert bundle.get_value_alias(bundle.default_value) == "CA"


def test_source_bound_column_fails_closed_in_legacy_evaluator_and_rust_plan():
    expression = ColumnRef(_column_ref()).rolling(2).mean()

    with pytest.raises(ValueError, match="source-bound Bundle DataColumnRef"):
        evaluate_column_input(ColumnRef(_column_ref()), SimpleNamespace())
    assert "source-bound Bundle DataColumnRef" in unsupported_alpha_plan_nodes(expression)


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

    assert isinstance(resolved, ContinuousAdjustmentExpr)
    assert isinstance(resolved.operand, ColumnRef)
    assert resolved.operand.column == _column_ref()
    assert resolved._structural_key() != adjust_column(
        ColumnRef(_column_ref()), {**policy, "price_basis": "vwap"},
    )._structural_key()
    assert any(
        "Alpha batch plan cannot execute this adjustment expression" in blocker
        for blocker in unsupported_alpha_plan_nodes(resolved)
    )
    with pytest.raises(ValueError, match="requires the Nautilus native data engine"):
        resolved.evaluate(SimpleNamespace(source=None))


@pytest.mark.parametrize("native_alpha", [False, True])
def test_rust_plan_resolves_exact_bundle_column_as_an_input_frame(native_alpha):
    from alpha.factor import ColumnRef as NativeColumnRef
    from tools.factors.adapters.alpha.planning.batch import evaluate_alpha_batch_plan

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
    column = NativeColumnRef(ref) if native_alpha else ColumnRef(ref)
    expression = column.rolling(3).semantics(min_periods=1).mean()

    assert unsupported_alpha_plan_nodes(expression) == ("source-bound Bundle DataColumnRef",)
    assert unsupported_alpha_plan_nodes(expression, ctx) == ()
    result, = evaluate_alpha_batch_plan([expression], ctx)
    assert calls == [(ref, ("A",))]
    np.testing.assert_allclose(
        result["A"].to_numpy(), pd.Series(values).rolling(3, min_periods=1).mean(),
    )


def test_alpha_plan_unions_bundle_sources_across_nodes_with_native_timeline():
    from tools.factors.adapters.alpha.inputs.timeline import build_panel_timeline

    index = pd.date_range("2026-01-05 09:00", periods=4, freq="min")
    first_ref = _column_ref()
    second_ref = _column_ref(
        authority="manager-b", installation_ref="install-b", node_id="node-b",
        bundle_id="Remote", member_id="RemoteFuturesMIN1",
    )
    source_frames = {
        first_ref: pd.DataFrame({"A": [10.0, 20.0]}, index=index[1:3]),
        second_ref: pd.DataFrame({"A": [100.0, 200.0]}, index=index[2:4]),
    }

    class Source:
        def resolve_data_column_ref(self, requested, *, context):
            assert context.products == ("A",)
            return source_frames[requested]

    native = pd.DataFrame({DataColumn.CLOSE.name: [1.0, 2.0]}, index=index[:2])
    preloaded = {("A", DataFreq.MIN1.name): native}
    context = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1, source=Source(), cache={},
        preloaded=preloaded,
        panel_timeline=build_panel_timeline(("A",), DataFreq.MIN1, preloaded),
    )
    expression = ColumnRef(first_ref) + ColumnRef(second_ref)

    result = expression.evaluate(ctx=context)

    assert result.index.equals(index)
    assert result["A"].iloc[2] == 120.0
    assert result["A"].iloc[[0, 1, 3]].isna().all()


def test_backtest_does_not_reuse_adjusted_bundle_column_by_default():
    ref = _column_ref()
    expression = adjust_column(ColumnRef(DataColumn.CLOSE), {
        "method": "ratio",
        "direction": "backward",
        "price_basis": "previous_trading_day_close",
        "anchor": "first_contract",
    }, bundle_adjusted_data=ColumnRef(ref)).rolling(3).mean()
    from tools.factors.adapters.alpha.planning.incremental import shared_factor_plan_spec

    plan, _ = shared_factor_plan_spec(
        {"adjusted": expression}, ("A",), source_freq=DataFreq.MIN1,
        factor_mode="precomputed",
    )
    assert plan["columns"] == ["CLOSE"]
    assert plan["adjustment_operators"][0]["reuse_source_data"] is False


def test_backtest_reuses_adjusted_bundle_column_only_for_exact_policy_when_enabled():
    ref = _column_ref()
    from tools.factors.adapters.alpha.planning.incremental import shared_factor_plan_spec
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

    plan, _ = shared_factor_plan_spec(
        {"adjusted": expression}, ("A",), source_freq=DataFreq.MIN1,
        factor_mode="precomputed",
    )
    assert plan["columns"] == ["close_price_adjusted"]
    assert plan["column_refs"] == [ref.manifest()]
    assert plan["adjustment_operators"] == []
    assert plan["column_reuse_policies"][0]["reuse_source_data"] is True

    for mode in ("paper", "live"):
        current, _ = shared_factor_plan_spec(
            {"adjusted": expression}, ("A",), source_freq=DataFreq.MIN1,
            factor_mode="precomputed", execution_mode=mode,
        )
        assert current["columns"] == ["CLOSE"]
        assert not any(current["column_refs"])
        assert not any(current["column_reuse_policies"])
        assert len(current["adjustment_operators"]) == 1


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
    from tools.factors.adapters.alpha.planning.incremental import shared_factor_plan_spec

    plan, _ = shared_factor_plan_spec(
        {"adjusted": expression}, ("A",), source_freq=DataFreq.MIN1,
        factor_mode="precomputed",
    )
    assert plan["columns"] == ["close_price_adjusted"]
    assert plan["adjustment_operators"] == []

    wrong_policy = ContinuousAdjustmentPolicy.causal()
    mismatched = adjust_column(
        ColumnRef(DataColumn.CLOSE), wrong_policy,
        bundle_adjusted_data=ColumnRef(ref), reuse_source_data=True,
    ).rolling(2).mean()
    mismatched_plan, _ = shared_factor_plan_spec(
        {"adjusted": mismatched}, ("A",), source_freq=DataFreq.MIN1,
        factor_mode="precomputed",
    )
    assert mismatched_plan["columns"] == ["CLOSE"]
    assert mismatched_plan["adjustment_operators"][0]["direction"] == "backward"


def test_source_bound_factor_requires_alpha_plan_without_python_math_fallback(monkeypatch):
    from alpha.factor import compiler

    expression = ColumnRef(_column_ref()).rolling(3).mean()
    monkeypatch.setattr(compiler, "compile_plan", lambda *_args: None)
    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1,
        source=SimpleNamespace(
            resolve_data_column_ref=lambda *_args, **_kwargs: pd.DataFrame({"A": [1.0]}),
        ),
        cache={}, preloaded={},
    )

    with pytest.raises(RuntimeError, match="no Alpha Rust execution plan"):
        expression.evaluate(ctx=ctx)


def test_legacy_batch_preload_does_not_guess_bundle_column_source():
    from tools.factors.adapters.alpha.execution.batch import _preload

    factor = SimpleNamespace(_expr=ColumnRef(_column_ref()))
    assert _preload(
        [factor], ("A",), DataFreq.MIN1, None, None, None,
    ) == {}


def test_nested_adjustment_is_not_evaluated_by_a_python_source_adapter():
    ref = _column_ref(adjustment={
        "state": "raw", "method": "none", "direction": "none",
        "price_basis": "raw_close", "anchor": "none",
    })
    policy = {
        "method": "ratio",
        "direction": "backward",
        "price_basis": "settlement_price",
        "anchor": "first_contract",
    }
    nested = adjust_column(ColumnRef(ref), policy)
    expression = nested.rolling(3).mean()
    from tools.factors.adapters.alpha.planning.incremental import shared_factor_plan_spec

    plan, _ = shared_factor_plan_spec(
        {"nested": expression}, ("A",), source_freq=DataFreq.MIN1,
        factor_mode="incremental",
    )
    assert plan["adjustment_operators"][0]["direction"] == "backward"
    assert plan["column_refs"] == [ref.manifest()]


@pytest.mark.parametrize("mode", ["paper", "live"])
def test_paper_and_live_reject_precomputed_adjusted_columns(mode):
    ref = _column_ref()
    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1,
        source=SimpleNamespace(resolve_data_column_ref=lambda *_args, **_kwargs: pd.DataFrame({"A": [1.0]})),
        cache={}, preloaded={}, execution_mode=mode,
    )

    with pytest.raises(ValueError, match="cannot be used for"):
        evaluate_column_input(ColumnRef(ref), ctx)
    with pytest.raises(ValueError, match="precomputed adjusted column"):
        evaluate_column_input(ColumnRef(DataColumn.CLOSE_ADJUSTED), ctx)

    expression = adjust_column(
        ColumnRef(ref), {
            "method": "ratio",
            "direction": "backward",
            "price_basis": "previous_trading_day_close",
            "anchor": "first_contract",
        },
    ).rolling(2).mean()
    from tools.factors.adapters.alpha.planning.incremental import (
        UnsupportedByAlphaPlan, shared_factor_plan_spec,
    )
    with pytest.raises(UnsupportedByAlphaPlan, match="not representable"):
        shared_factor_plan_spec(
            {"adjusted": expression}, ("A",), source_freq=DataFreq.MIN1,
            factor_mode="incremental",
        )


@pytest.mark.parametrize("mode", ["paper", "live"])
def test_incremental_realtime_mode_rejects_precomputed_but_plans_raw_adjustment(mode):
    from tools.factors.adapters.alpha.execution.compiler import (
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
    from tools.factors.adapters.alpha.planning.incremental import (
        shared_factor_plan_spec,
    )
    plan, _ = shared_factor_plan_spec(
        {"nested": nested}, ("A",), source_freq=DataFreq.MIN1,
        factor_mode="incremental",
    )
    assert plan["adjustment_operators"]
    assert plan["column_refs"] == [raw_ref.manifest()]


def test_bundle_column_adapter_must_return_every_requested_product():
    class Source:
        def resolve_data_column_ref(self, _ref, *, context):
            return pd.DataFrame({"B": [1.0, 2.0]})

    ctx = EvaluateContext(
        products=("A",), freq=DataFreq.MIN1, source=Source(), cache={}, preloaded={},
    )
    with pytest.raises(ValueError, match="omitted requested products: A"):
        evaluate_column_input(ColumnRef(_column_ref()), ctx)



@pytest.mark.parametrize("mode", ["paper", "live"])
def test_realtime_checks_alpha_columns_after_parameter_resolution(mode):
    from alpha.factor import ColumnRef as AlphaColumnRef, ParamRef as AlphaParamRef
    from types import SimpleNamespace
    from tools.factors.adapters.alpha.planning.incremental import (
        UnsupportedByAlphaPlan, shared_factor_plan_spec,
    )

    stored = _column_ref()
    parameter = SimpleNamespace(alias="ExternalPrice", default_value=stored)
    for expression in (AlphaColumnRef(stored), AlphaParamRef(parameter)):
        with pytest.raises(UnsupportedByAlphaPlan, match="precomputed.*backtest-only"):
            shared_factor_plan_spec(
                {"external": expression}, ("A",), source_freq=DataFreq.MIN1,
                execution_mode=mode,
            )

    for column in (
        ColumnRef(DataColumn.CLOSE_ADJUSTED),
        AlphaColumnRef(DataColumn.CLOSE_ADJUSTED),
        AlphaColumnRef("CA"),
    ):
        plan, _ = shared_factor_plan_spec(
            {"adjusted": column}, ("A",),
            source_freq=DataFreq.MIN1, execution_mode=mode,
        )
        assert plan["adjustment_operators"]
        assert plan["columns"] == ["CLOSE"]


def test_alpha_native_adjusted_alias_cannot_hide_a_nested_adjustment_in_ratio_input():
    from alpha.factor import ColumnRef as NativeColumnRef, ContinuousAdjustmentOperator, adjust_column
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    close = NativeColumnRef(DataColumn.CLOSE)
    expression = adjust_column(
        close, ContinuousAdjustmentOperator(),
        ratio_numerator=NativeColumnRef("CA") + close, ratio_denominator=close,
    )

    with pytest.raises(ValueError, match="ratio inputs cannot contain another continuous adjustment"):
        alpha_plan_spec(expression, products=("T",), source_freq=DataFreq.MIN1)
