"""Check whether host adapter nodes can be lowered to Alpha batch plans."""

from __future__ import annotations

from typing import Any

import numpy as np
from alpha.factor import expression_children


def alpha_batch_plan_eligible(expression: "FactorExpr") -> bool:
    """Check Alpha's batch support after the host window has been lowered."""
    from alpha.factor.compiler.inspect import plan_blockers
    from alpha.factor.operators.adjustment import ContinuousAdjustmentExpr
    from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeOp as HostGroupByScopeOp
    from tools.factors.adapters.alpha.rolling.op import HostRollingOp
    from tools.factors.adapters.alpha.refs import ConstExpr as HostConstExpr

    if plan_blockers(expression, execution="batch"):
        return False
    seen: set[int] = set()

    def visit(node: Any) -> bool:
        identity = id(node)
        if identity in seen:
            return True
        seen.add(identity)
        if getattr(node, "_alpha_dynamic_default", False):
            return True
        if isinstance(node, HostRollingOp):
            window = node.window
            if isinstance(window, HostConstExpr):
                window = window.value
            minimum = node.min_periods
            if isinstance(minimum, HostConstExpr):
                minimum = minimum.value
            rolling_op = node.op.removeprefix("rolling_")
            expected_data = 2 if rolling_op in {"corr", "cov"} else 1
            numeric_window = (
                isinstance(window, (int, np.integer))
                or isinstance(window, str)
                and window.strip().lstrip("-").isdigit()
            )
            if (
                isinstance(window, bool)
                or not numeric_window
                or int(window) <= 0
                or node._n_data != expected_data
                or node.trunc_start is not None
                or node.trunc_end is not None
                or (minimum is not None and (
                    isinstance(minimum, bool)
                    or not isinstance(minimum, (int, np.integer))
                ))
            ):
                return False
            if rolling_op == "quantile":
                try:
                    quantile = float(node.quantile)
                except (AttributeError, TypeError, ValueError):
                    return False
                if not np.isfinite(quantile) or not 0.0 <= quantile <= 1.0:
                    return False
        if isinstance(node, ContinuousAdjustmentExpr):
            return visit(node.operand)
        if isinstance(node, HostGroupByScopeOp):
            return False
        return all(visit(child) for child in expression_children(node))

    return visit(expression)
