from __future__ import annotations

import gc
from types import SimpleNamespace
import weakref

import numpy as np
import pandas as pd

from server.jobs.ic_analysis.execution import _ICComputeResult
from server.jobs.ic_analysis.response import build_ic_response
from tools.data.types import DataFreq
from tools.factors.adapters.alpha.evaluation.run_result import FactorRunResult
from tests.calc import ic_audit as ic_module


class _DisposableFactor:
    def __init__(self, alias: str = "Factor") -> None:
        self.alias = alias
        self.name = alias
        self.freq = None
        self.clear_count = 0

    def clear(self) -> None:
        self.clear_count += 1


def test_ic_scratch_factor_result_is_discarded_after_extraction(monkeypatch):
    scratch_factor = _DisposableFactor("CrossSectionIC")
    scratch_factor.table = pd.DataFrame({"IC": [0.25]})
    scratch_factor.evaluate = lambda products, **kwargs: None
    scratch_factor.get_intermediate = lambda name: pd.DataFrame({"P": [1.0]})

    class _ICFamily:
        def get_factor(self, **params):
            return scratch_factor

    class _Tester:
        products = ["P"]
        start_date = None
        end_date = None
        start_dt = None
        end_dt = None

        def __init__(self):
            self.results = {
                scratch_factor: SimpleNamespace(data_present_mask=pd.DataFrame({"P": [True]}))
            }
            self.discarded = []

        def _get_result(self, factor):
            return self.results[factor]

        def discard_result(self, factor):
            self.discarded.append(factor)
            self.results.pop(factor, None)
            factor.clear()

    tester = _Tester()
    from tools.analytics.factor_analysis import ic as ic_core
    monkeypatch.setattr(ic_core, "CrossSectionIC", _ICFamily)
    monkeypatch.setattr(ic_module, "prepare_evaluation_batch", lambda *a, **kw: object())
    monkeypatch.setattr(ic_module, "evaluate_factors", lambda *a, **kw: None)
    released = []
    monkeypatch.setattr(ic_module, "release_evaluation_batch", released.append)

    output = ic_module.capture_ic_audit_tables(
        tester,
        {},
        [SimpleNamespace(_source_freq=DataFreq.MIN1)],
    )

    assert tester.discarded == [scratch_factor]
    assert tester.results == {}
    assert len(released) == 1
    assert output[1].tolist() == [0.25]


def test_ic_response_replacement_discards_previous_alias_result():
    old_factor = _DisposableFactor("Signal|N:1m")
    new_factor = _DisposableFactor("Signal|N:1m")
    old_result = SimpleNamespace(
        ic_series=pd.Series([0.1]),
        ic_stats=pd.Series({"mean": 0.1}),
    )
    new_result = SimpleNamespace(
        ic_series=pd.Series([0.2]),
        ic_stats=pd.Series({"mean": 0.2}),
    )

    class _Tester:
        def __init__(self):
            self.factors = [old_factor]
            self.results = {old_factor: old_result, new_factor: new_result}
            self.discarded = []

        def discard_result(self, factor):
            self.discarded.append(factor)
            self.results.pop(factor, None)
            factor.clear()

    tester = _Tester()
    compute = _ICComputeResult()
    compute.factor_by_column[new_factor.alias] = new_factor
    compute.series_by_column_lag[new_factor.alias] = {0: pd.Series([0.2], dtype=float)}
    compute.stats_by_column_lag[new_factor.alias] = {0: pd.Series({"mean": 0.2}, dtype=float)}
    compute.temporal_support_by_column_lag[new_factor.alias] = {0: {
        "schema_version": "temporal-support-v1",
        "support_status": "estimable",
        "overlap_lag_signal_steps": 3,
    }}

    response = build_ic_response(
        tester,
        [new_factor.alias],
        [],
        compute,
        "paths",
        [0],
        0,
        None,
        None,
    )

    assert tester.factors == [new_factor]
    assert tester.discarded == [old_factor]
    assert old_factor not in tester.results
    assert new_factor in tester.results
    assert response["factors"][0]["temporal_support"]["overlap_lag_signal_steps"] == 3
