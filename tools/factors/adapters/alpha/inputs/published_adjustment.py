"""Evaluate a data provider's published affine price transforms in Alpha."""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd


def apply_published_adjustment(
    frame: pd.DataFrame, columns: Mapping[str, str],
) -> dict[str, pd.Series]:
    from alpha.factor import ColumnRef, EvalContext
    from alpha.factor.compiler import compile_plan
    from tools.data.types import DataColumn

    multiplier = ColumnRef(DataColumn.ADJUSTMENT_MUL.name)
    offset = ColumnRef(DataColumn.ADJUSTMENT_ADD.name)
    expressions = [ColumnRef(raw) * multiplier + offset for raw in columns.values()]
    # The transform is pointwise. A positional axis preserves the provider's
    # row order and duplicate/native time labels without building a time grid.
    lane = "price"
    inputs = frame.set_axis(pd.RangeIndex(len(frame)), axis=0)
    outputs = compile_plan(expressions, EvalContext(products=(lane,), preloaded={lane: inputs}))
    if outputs is None:
        raise RuntimeError("Alpha could not compile the published price adjustment")
    return {
        column: output[lane].set_axis(frame.index)
        for column, output in zip(columns, outputs, strict=True)
    }
