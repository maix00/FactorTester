"""Native batch evaluation used by the manual window audit workbooks."""
from __future__ import annotations

import pandas as pd

from tools.data.types import DataColumn, DataFreq, DataTime, finest_index
from tools.factors import FactorFamily
from tools.factors.authoring import ColumnRef
from tools.factors.adapters.alpha.rolling.windows import _resolve_windows
from tools.factors.adapters.alpha.execution.batch import (
    prepare_evaluation_batch, evaluate_factors, release_evaluation_batch,
)


def window_audit_series(product, windows, times, *, operation):
    if not times:
        raise ValueError("window audit requires price times")
    bounds = []
    for value in (times[0], times[-1]):
        value = pd.Timestamp(value)
        bounds.append(DataTime(ts=value.tz_localize("Asia/Shanghai") if value.tzinfo is None else value))
    roots = {}
    prepared = None
    try:
        for name, window in windows:
            common, bars, _ = _resolve_windows(window, DataFreq.MIN1, [product])
            if not common:
                raise ValueError(f"{name}: window does not resolve to common bars")
            column = ColumnRef(DataColumn.OPEN_ADJUSTED)
            if operation == "shift":
                expression = column.shift(bars)
            elif operation == "rolling_mean":
                # The workbook explicitly checks its historical half-window
                # policy. Do not change Alpha's full-window default globally.
                expression = column.rolling(bars).semantics(min_periods=max(1, bars // 2)).mean()
            else:
                raise ValueError(f"unsupported audit operation: {operation}")
            family = type(f"_Audit_{operation}_{bars}", (FactorFamily,), {
                "source_freq": DataFreq.MIN1,
                "factor_expr": staticmethod(lambda expression=expression: expression),
            })
            roots[name] = family().get_factor(**{"$F": "1min", "$Rev": "0"})
        kwargs = dict(products=[product], freq=DataFreq.MIN1, start_dt=bounds[0], end_dt=bounds[1])
        prepared = prepare_evaluation_batch(list(roots.values()), **kwargs)
        evaluate_factors(list(roots.values()), prepared=prepared, **kwargs)
        result = {}
        for name, root in roots.items():
            series = pd.to_numeric(root.table[product], errors="raise").copy()
            index = pd.DatetimeIndex(finest_index(series.index))
            series.index = index.tz_convert("Asia/Shanghai").tz_localize(None) if index.tz is not None else index
            result[name] = series
        return result
    finally:
        try:
            for root in roots.values():
                root.clear()
        finally:
            if prepared is not None:
                release_evaluation_batch(prepared)
