"""TradeResearch column references bound to Alpha adjustment operators."""

from __future__ import annotations

from typing import Any

from alpha.factor import FactorExpr as AlphaFactorExpr
from alpha.factor.operators.adjustment import adjust_column as alpha_adjust_column


def _factor_or_column(value: Any) -> Any:
    if value is None or isinstance(value, AlphaFactorExpr):
        return value
    from tools.factors.adapters.alpha.refs import ColumnRef, ParamRef
    from tools.parameters.Parameter import Parameter

    if isinstance(value, Parameter):
        return ParamRef(value)
    return ColumnRef(value)


def adjust_column(
    value: Any,
    policy: Any,
    *,
    direction: Any = None,
    ratio_numerator: Any = None,
    ratio_denominator: Any = None,
    bundle_adjusted_data: Any = None,
    reuse_source_data: Any = None,
) -> AlphaFactorExpr:
    """Keep TradeResearch data identities while delegating the operator to Alpha."""
    manifest = getattr(policy, "manifest", None)
    if callable(manifest):
        policy = manifest()
    operand = _factor_or_column(value)
    numerator = _factor_or_column(ratio_numerator)
    denominator = _factor_or_column(ratio_denominator)
    bundle_data = _factor_or_column(bundle_adjusted_data)
    if direction is not None and not isinstance(direction, AlphaFactorExpr):
        direction = _factor_or_column(direction) if hasattr(direction, "alias") else direction
    if reuse_source_data is not None and not isinstance(reuse_source_data, AlphaFactorExpr):
        reuse_source_data = (
            _factor_or_column(reuse_source_data)
            if hasattr(reuse_source_data, "alias") else reuse_source_data
        )
    return alpha_adjust_column(
        operand, policy, direction=direction,
        ratio_numerator=numerator, ratio_denominator=denominator,
        bundle_adjusted_data=bundle_data,
        reuse_source_data=reuse_source_data,
    )
