from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from tools.data.types import DataColumn, DataColumnRef, DataFreq, DataTime
from tools.factors import FactorFamily
from tools.factors.authoring import ColumnRef


class _AutoFrequencyFamily(FactorFamily):
    @staticmethod
    def factor_expr():
        return ColumnRef(DataColumn.CLOSE)


class _Product:
    name = "AUTO_FREQUENCY_PRODUCT"

    def list_available_freqs(self):
        return [DataFreq.MIN1]


class _Meta:
    def __init__(self, data):
        self.data = data

    def get_and_adjust_cols(
        self, columns, *, copy=False, start_dt=None, end_dt=None,
        warmup_window=None,
    ):
        return self.data[columns]


class _DataProduct(_Product):
    def __init__(self):
        times = pd.date_range("2026-01-05 09:01", periods=4, freq="min")
        index = pd.MultiIndex.from_arrays(
            [times.normalize(), times], names=["DAY1", "MIN1"],
        )
        self.MIN1 = _Meta(
            pd.DataFrame({"CLOSE": [1.0, 2.0, 3.0, 4.0]}, index=index),
        )


class _ZeroSignalFamily(FactorFamily):
    @staticmethod
    def factor_expr():
        close = ColumnRef(DataColumn.CLOSE)
        return close - close


class _OtherAutoFrequencyFamily(FactorFamily):
    @staticmethod
    def factor_expr():
        return ColumnRef(DataColumn.CLOSE) + 1


def _bundle_column() -> DataColumnRef:
    return DataColumnRef(
        column_key="close_adjusted", factor_name_token="CA", value_type="float64",
        authority="manager-a", bundle_id="Local", bundle_version="1",
        bundle_fingerprint="sha256:" + "a" * 64, member_id="LocalFuturesMIN1",
        installation_ref="install-a", node_id="node-a",
        product_ref="Product/Futures/ContinuousSeries/T.CFE",
        source_column="close_price_adjusted",
    )


class _BundleSignalFamily(FactorFamily):
    source_freq = DataFreq.MIN1

    @staticmethod
    def factor_expr():
        return ColumnRef(_bundle_column()).rolling(2).semantics(min_periods=1).mean()


def test_evaluation_session_sends_single_auto_frequency_root_through_alpha_batch(
    monkeypatch,
):
    from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession

    product = _Product()
    factor = _AutoFrequencyFamily().get_factor(**{"$F": "1m"})
    assert factor._source_freq is None
    calls = []

    def evaluate(factors, **kwargs):
        calls.append((list(factors), kwargs))

    monkeypatch.setattr("tools.factors.adapters.alpha.execution.batch.evaluate_factors", evaluate)
    tester = FactorEvaluationSession(products=[product], alias="batch-dispatch")

    tester.calc_factor(factor)

    assert len(calls) == 1
    assert calls[0][0] == [factor]
    assert calls[0][1]["freq"] is DataFreq.MIN1
    assert calls[0][1]["products"] == {product}


def test_evaluation_session_batches_roots_with_the_same_inferred_frequency(
    monkeypatch,
):
    from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession

    product = _Product()
    first = _AutoFrequencyFamily().get_factor(**{"$F": "1m"})
    second = _OtherAutoFrequencyFamily().get_factor(**{"$F": "1m"})
    calls = []
    monkeypatch.setattr(
        "tools.factors.adapters.alpha.execution.batch.evaluate_factors",
        lambda factors, **kwargs: calls.append((list(factors), kwargs)),
    )
    tester = FactorEvaluationSession(products=[product], alias="same-frequency-batch")

    tester.calc_factor([first, second])

    assert len(calls) == 1
    assert calls[0][0] == [first, second]
    assert calls[0][1]["freq"] is DataFreq.MIN1


def test_evaluation_session_rejects_arbitrary_factor_like_objects():
    from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession

    tester = FactorEvaluationSession(products=[_Product()], alias="unsupported-like-object")
    fake = SimpleNamespace(evaluate=lambda *_args, **_kwargs: None)

    with pytest.raises(TypeError, match="PrecomputedFactorArtifact"):
        tester.calc_factor([fake])


def test_evaluation_session_auto_frequency_path_executes_through_alpha_rust_plan(
    monkeypatch,
):
    from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession
    from tools.factors.runtime_context import _active_evaluation_session

    product = _DataProduct()
    factor = _ZeroSignalFamily().get_factor(**{"$F": "1m", "$Rev": "0"})
    calls = []
    from tools.factors.adapters.alpha.planning import batch as alpha_batch_plan

    execute = alpha_batch_plan.evaluate_alpha_batch_plan

    def record_plan(expressions, context):
        calls.append(len(expressions))
        return execute(expressions, context)

    monkeypatch.setattr(
        alpha_batch_plan, "evaluate_alpha_batch_plan", record_plan,
    )

    def reject_recursive_expression_evaluation(*_args, **_kwargs):
        raise AssertionError(
            "Factor runtime must consume the Alpha batch output directly"
        )

    from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr
    monkeypatch.setattr(
        TradeResearchFactorExpr, "evaluate", reject_recursive_expression_evaluation,
    )
    start = DataTime.from_dict(
        {"date": "2026-01-05", "time": "09:00", "tz": "Asia/Shanghai"},
        precision="exact",
    )
    end = DataTime.from_dict(
        {"date": "2026-01-05", "time": "09:04", "tz": "Asia/Shanghai"},
        precision="exact",
    )
    tester = FactorEvaluationSession(
        products=[product], start_dt=start, end_dt=end,
        alias="alpha-batch-dispatch",
    )
    token = _active_evaluation_session.set(tester)
    try:
        tester.calc_factor(factor)
    finally:
        _active_evaluation_session.reset(token)

    assert calls == [2]
    result = tester.results[factor]
    assert list(result.table.columns) == [product]
    assert result.table[product].tolist() == [0.0, 0.0, 0.0, 0.0]


def test_direct_factor_evaluation_passes_bundle_source_into_alpha_plan():
    product = _DataProduct()
    factor = _BundleSignalFamily().get_factor(**{"$F": "1m"})
    reference = _bundle_column()
    calls = []

    class Source:
        def resolve_data_column_ref(self, requested, *, context):
            calls.append((requested, tuple(context.products)))
            return pd.DataFrame(
                {product: [10.0, 20.0, 30.0, 40.0]},
                index=product.MIN1.data.index,
            )

    start = DataTime.from_dict(
        {"date": "2026-01-05", "time": "09:00", "tz": "Asia/Shanghai"},
        precision="exact",
    )
    end = DataTime.from_dict(
        {"date": "2026-01-05", "time": "09:04", "tz": "Asia/Shanghai"},
        precision="exact",
    )

    result = factor.evaluate(
        [product], start_dt=start, end_dt=end, source=Source(),
    )

    assert calls == [(reference, (product,))]
    assert result[product].tolist() == [10.0, 15.0, 25.0, 35.0]
