from __future__ import annotations

from types import SimpleNamespace

import pandas as pd
import pytest

from tools.data.types import DataColumn, DataFreq, DataTime
from tools.factors import FactorFamily
from tools.factors.host.authoring import ColumnRef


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


def test_factor_tester_sends_single_auto_frequency_root_through_alpha_batch(
    monkeypatch,
):
    from tools.factors.FactorTester import FactorTester

    product = _Product()
    factor = _AutoFrequencyFamily().get_factor(**{"$F": "1m"})
    assert factor._source_freq is None
    calls = []

    def evaluate(factors, **kwargs):
        calls.append((list(factors), kwargs))

    monkeypatch.setattr("tools.factors.evaluation.evaluate_factors", evaluate)
    tester = FactorTester(products=[product], alias="batch-dispatch")

    tester.calc_factor(factor)

    assert len(calls) == 1
    assert calls[0][0] == [factor]
    assert calls[0][1]["freq"] is DataFreq.MIN1
    assert calls[0][1]["products"] == {product}


def test_factor_tester_batches_roots_with_the_same_inferred_frequency(
    monkeypatch,
):
    from tools.factors.FactorTester import FactorTester

    product = _Product()
    first = _AutoFrequencyFamily().get_factor(**{"$F": "1m"})
    second = _OtherAutoFrequencyFamily().get_factor(**{"$F": "1m"})
    calls = []
    monkeypatch.setattr(
        "tools.factors.evaluation.evaluate_factors",
        lambda factors, **kwargs: calls.append((list(factors), kwargs)),
    )
    tester = FactorTester(products=[product], alias="same-frequency-batch")

    tester.calc_factor([first, second])

    assert len(calls) == 1
    assert calls[0][0] == [first, second]
    assert calls[0][1]["freq"] is DataFreq.MIN1


def test_factor_tester_rejects_arbitrary_legacy_factor_like_objects():
    from tools.factors.FactorTester import FactorTester

    tester = FactorTester(products=[_Product()], alias="unsupported-like-object")
    fake = SimpleNamespace(evaluate=lambda *_args, **_kwargs: None)

    with pytest.raises(TypeError, match="PrecomputedFactorArtifact"):
        tester.calc_factor([fake])


def test_factor_tester_auto_frequency_path_executes_through_alpha_rust_plan(
    monkeypatch,
):
    from tools.factors.FactorTester import FactorTester, _active_tester

    product = _DataProduct()
    factor = _ZeroSignalFamily().get_factor(**{"$F": "1m", "$Rev": "0"})
    calls = []
    from tools.factors.evaluation import alpha_batch_plan

    execute = alpha_batch_plan.evaluate_alpha_batch_plan

    def record_plan(expressions, context):
        calls.append(len(expressions))
        return execute(expressions, context)

    monkeypatch.setattr(
        alpha_batch_plan, "evaluate_alpha_batch_plan", record_plan,
    )
    start = DataTime.from_dict(
        {"date": "2026-01-05", "time": "09:00", "tz": "Asia/Shanghai"},
        precision="exact",
    )
    end = DataTime.from_dict(
        {"date": "2026-01-05", "time": "09:04", "tz": "Asia/Shanghai"},
        precision="exact",
    )
    tester = FactorTester(
        products=[product], start_dt=start, end_dt=end,
        alias="alpha-batch-dispatch",
    )
    token = _active_tester.set(tester)
    try:
        tester.calc_factor(factor)
    finally:
        _active_tester.reset(token)

    assert calls == [2]
    result = tester.results[factor]
    assert list(result.table.columns) == [product]
    assert result.table[product].tolist() == [0.0, 0.0, 0.0, 0.0]
