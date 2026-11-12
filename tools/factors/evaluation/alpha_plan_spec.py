"""Adapt TradeResearch expressions to Alpha's factor-plan serializer.

TradeResearch resolves its source and calendar inputs, lowers host scope
wrappers into Alpha nodes, then delegates the plan contract to
``alpha.factor.compiler.spec``. Operator serialization remains owned by Alpha.
"""

from __future__ import annotations

from typing import Any


def alpha_plan_spec(
    expression: Any, *, source_freq=None, products=(), session_calendar=None,
    factor_mode: str | None = None, warmup_only: bool = False,
) -> dict[str, Any] | None:
    from alpha.factor import FactorExpr as AlphaFactorExpr
    from alpha.factor.compiler.spec import to_plan_spec
    from tools.factors.adapters.alpha.expression import EvaluateContext
    from tools.factors.evaluation.alpha_host_lowering import (
        lower_alpha_host_expression,
    )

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
    vendor_expression = lower_alpha_host_expression(
        expression, conversion_context, preserve_adjustments=True,
    )
    if not isinstance(vendor_expression, AlphaFactorExpr):
        return None
    return to_plan_spec(
        [vendor_expression], products=product_universe,
        factor_mode=factor_mode, source_freq=source_freq,
        session_calendar=session_calendar, warmup_only=warmup_only,
    )
