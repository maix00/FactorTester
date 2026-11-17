from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from alpha.factor import (
    ColumnRef,
    CompositeExpr,
    EvalContext,
    WhereOp,
    expr_max,
    expr_min,
    where,
)
from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.expression import EvaluateContext as TradeResearchEvaluateContext
from tools.factors.authoring import (
    ColumnRef as TradeResearchColumnRef,
    ConstExpr as TradeResearchConstExpr,
    expr_max as trade_research_expr_max,
    expr_min as trade_research_expr_min,
    where as trade_research_where,
)


def test_pointwise_aliases_build_alpha_nodes_and_execute_in_one_plan():
    index = pd.date_range("2026-01-05", periods=4, freq="min")
    frames = {
        "A": pd.DataFrame(
            {"A": [1.0, 4.0, 2.0, 3.0], "B": [2.0, 2.0, 5.0, 1.0]},
            index=index,
        )
    }
    ctx = EvalContext(products=("A",), preloaded=frames)
    left, right = ColumnRef("A"), ColumnRef("B")

    maximum = expr_max(left, right, 3.0)
    minimum = expr_min(left, right, 3.0)
    conditional = where(left > right, maximum, minimum)

    assert isinstance(maximum, CompositeExpr)
    assert isinstance(minimum, CompositeExpr)
    assert isinstance(conditional, WhereOp)
    np.testing.assert_allclose(
        conditional.evaluate(ctx)["A"].to_numpy(), [1.0, 4.0, 2.0, 3.0],
    )


@pytest.mark.parametrize("constructor", [expr_max, expr_min])
def test_pointwise_extreme_requires_an_expression(constructor):
    with pytest.raises(ValueError, match="requires at least one argument"):
        constructor()


def test_pointwise_extreme_single_argument_preserves_expression_identity():
    expression = ColumnRef("A")

    assert expr_max(expression) is expression
    assert expr_min(expression) is expression


def test_trade_research_authoring_adapters_keep_execution_in_alpha_rust():
    index = pd.date_range("2026-01-05", periods=4, freq="min")
    frame = pd.DataFrame(
        {"CLOSE": [1.0, 4.0, 2.0, 3.0], "VOLUME": [2.0, 2.0, 5.0, 1.0]},
        index=index,
    )
    context = TradeResearchEvaluateContext(
        products=("A",),
        freq=DataFreq.MIN1,
        preloaded={("A", DataFreq.MIN1.name): frame},
    )
    close = TradeResearchColumnRef(DataColumn.CLOSE)
    volume = TradeResearchColumnRef(DataColumn.VOLUME)
    expression = trade_research_where(
        close > volume,
        trade_research_expr_max(close, volume, 3.0),
        trade_research_expr_min(close, volume, 3.0),
    )

    alpha_expression = where(
        close > volume, expr_max(close, volume, TradeResearchConstExpr(3.0)),
        expr_min(close, volume, TradeResearchConstExpr(3.0)),
    )
    assert expression.semantic_fingerprint() == alpha_expression.semantic_fingerprint()
    assert expression._get_alias() == alpha_expression._get_alias()

    np.testing.assert_allclose(
        expression.evaluate(ctx=context)["A"].to_numpy(), [1.0, 4.0, 2.0, 3.0],
    )
