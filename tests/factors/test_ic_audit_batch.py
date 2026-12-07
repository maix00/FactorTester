"""Keep Excel IC checks on the same Alpha native batch boundary as Jobs."""
from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from tests.calc.ic_audit import capture_ic_audit_tables
from tools.analytics.factor_analysis.expressions import NextReturns
from tools.data.types import DataColumn, DataFreq, DataTime
from tools.factors import FactorFamily
from tools.factors.authoring import ColumnRef
from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession


class _Prices:
    def __init__(self, values):
        times = pd.date_range("2026-01-05 09:01", periods=len(values), freq="min")
        self.data = pd.DataFrame({"CLOSE": values}, index=pd.MultiIndex.from_arrays(
            [times.normalize(), times], names=["DAY1", "MIN1"],
        ))

    def get_and_adjust_cols(self, columns, **kwargs):
        return self.data[columns]


class _Product:
    def __init__(self, name, values):
        self.name = name
        self.MIN1 = _Prices(values)

    def list_available_freqs(self):
        return [DataFreq.MIN1]


class _Signal(FactorFamily):
    source_freq = DataFreq.MIN1

    @staticmethod
    def factor_expr():
        return ColumnRef(DataColumn.CLOSE)


@pytest.mark.parametrize("lag", [0, 1])
def test_native_batch_audit_panels_match_explicit_forward_returns_and_rank_ic(lag):
    products = [
        _Product("A", [10., 11., 12., 11., 15., 16.]),
        _Product("B", [20., 19., 21., 24., 20., 25.]),
        _Product("C", [30., 35., 32., 31., 34., 33.]),
    ]
    session = FactorEvaluationSession(
        products=products,
        start_dt=DataTime(ts=pd.Timestamp("2026-01-05 09:01")),
        end_dt=DataTime(ts=pd.Timestamp("2026-01-05 09:06")),
    )
    signal = _Signal().get_factor(**{"$F": "1min", "$Rev": "0"})
    returns = NextReturns().get_factor(
        SC=DataColumn.CLOSE, RF="1min", S=1,
        **{"$F": "1min", "$Rev": "0"},
    )
    _, series, _, re_table, fe_table, mask = capture_ic_audit_tables(
        session, {"FE": signal, "RE": returns, "Lag": lag, "$F": "1min"}, [signal],
    )
    expected_fe = pd.DataFrame({p: p.MIN1.data.CLOSE for p in products})
    expected_fe = expected_fe.reindex(columns=fe_table.columns)
    expected_re = expected_fe.shift(-1) / expected_fe - 1
    np.testing.assert_allclose(fe_table.to_numpy(), expected_fe.to_numpy())
    np.testing.assert_allclose(re_table.to_numpy(), expected_re.to_numpy(), equal_nan=True)
    expected_ic = expected_fe.corrwith(expected_re.shift(-lag), axis=1, method="spearman")
    np.testing.assert_allclose(series.to_numpy(), expected_ic.to_numpy(), equal_nan=True)
    assert mask.to_numpy().all()

    # Exercise the actual Job scheduler too, including bounded prepared panels
    # and collection/disposal, rather than only testing the Excel adapter.
    from server.jobs.ic_analysis.execution import _compute_ic_groups
    key = ("signal", "MIN1", 1, "CLOSE", "MIN1", lag, "rank", signal.alias)
    computed = _compute_ic_groups(
        session, [(key, [signal])],
        {key: {"FE": signal, "RE": returns, "Lag": lag, "$F": "1min"}},
        lag, {signal.alias: "MIN1"},
    )
    np.testing.assert_allclose(
        computed.series_by_column_lag[signal.alias][lag].to_numpy(),
        expected_ic.to_numpy(), equal_nan=True,
    )


def test_retired_single_root_ic_executor_is_not_a_production_entrypoint():
    from tools.analytics.factor_analysis import ic

    assert not hasattr(ic, "run_ic_for_factor")
