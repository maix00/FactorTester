"""Temporary import shim for Alpha-owned factor-plan serialization.

TradeResearch adapts its data-column and calendar leaves, then delegates the
plan contract to ``alpha.factor.spec``. This module intentionally contains no
second operator walker or plan serializer.
"""

from __future__ import annotations

from typing import Any


def alpha_plan_spec(
    expression: Any, *, source_freq=None, products=(), session_calendar=None,
    factor_mode: str | None = None, warmup_only: bool = False,
) -> dict[str, Any] | None:
    from alpha.factor.core import FactorExpr as AlphaFactorExpr
    from alpha.factor.spec import to_plan_spec
    from tools.factors.expr.core import EvaluateContext, _alpha_batch_plan_expression

    expression = expression.resolve()
    product_universe = tuple(products)
    conversion_context = EvaluateContext(
        products=product_universe,
        freq=source_freq,
        panel_timeline=(
            session_calendar
            if session_calendar is not None or not warmup_only
            else object()
        ),
        execution_mode="incremental",
    )
    vendor_expression = _alpha_batch_plan_expression(
        expression, conversion_context, preserve_adjustments=True,
    )
    if not isinstance(vendor_expression, AlphaFactorExpr):
        return None
    return to_plan_spec(
        [vendor_expression], products=product_universe,
        factor_mode=factor_mode, source_freq=source_freq,
        session_calendar=session_calendar, warmup_only=warmup_only,
    )


def factor_alpha_plan_spec(factor: Any) -> dict[str, Any] | None:
    expression = getattr(factor, "_func_expr", None) or getattr(factor, "_expr", None)
    if expression is None:
        return None
    return alpha_plan_spec(expression)
