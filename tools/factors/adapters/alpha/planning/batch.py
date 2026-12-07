"""Bridge TradeResearch inputs to Alpha's Rust time × product plan."""
from __future__ import annotations

import pandas as pd

from tools.data.types import DataColumnRef
from alpha.factor import (
    ColumnRef,
    ConstExpr,
    WhereOp,
    ContinuousAdjustmentExpr,
    walk_expression,
)
from alpha.factor.operators.term_structure import TermStructureExpr as AlphaTermStructureExpr
from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.inputs.adjustment import matches_precomputed_adjustment
from tools.factors.adapters.alpha.planning import (
    alpha_batch_plan_context,
    lower_alpha_host_expression, lower_alpha_host_expressions,
)


def _walk(expressions):
    seen = set()
    for expression in expressions:
        for expr in walk_expression(
            expression, skip_children=lambda node: isinstance(node, AlphaTermStructureExpr),
        ):
            key = expr._structural_key()
            if key not in seen:
                seen.add(key)
                yield expr


def evaluate_alpha_batch_plan(expressions: list[FactorExpr], ctx: EvaluateContext) -> list[pd.DataFrame]:
    """Execute once for all products and outputs, sharing repeated subgraphs."""
    execution_mode = getattr(ctx, "execution_mode", "backtest")
    if execution_mode in {"paper", "live"}:
        raise RuntimeError(
            f"Rust panel plans are historical batch computations and cannot calculate "
            f"{execution_mode} signals; use the incremental Rust factor runtime"
        )
    if not expressions:
        return []
    from alpha.factor.compiler import ProductValueOp, compile_plan
    from alpha.factor.compiler.inspect import plan_blockers

    alpha_expressions = lower_alpha_host_expressions(expressions, ctx)
    for original, expression in zip(expressions, alpha_expressions, strict=True):
        if expression is None:
            blockers = _input_binding_blockers(original, ctx) or plan_blockers(original, execution="batch")
            blockers = blockers or (type(original).__name__,)
        else:
            blockers = plan_blockers(expression, execution="batch") or _input_binding_blockers(expression, ctx)
        if blockers:
            raise RuntimeError("factor expression has no Alpha Rust execution plan; " + ", ".join(blockers))
    panel_expressions = alpha_expressions
    if any(isinstance(expression, ConstExpr) for expression in alpha_expressions):
        # A scalar root has no product columns. Anchor it to the native
        # panel grid without changing the value, including NaN or signed zero.
        grid = ProductValueOp((1.0,) * len(ctx.products))
        panel_expressions = tuple(
            WhereOp(grid, expression, expression) if isinstance(expression, ConstExpr) else expression
            for expression in alpha_expressions
        )
    result = compile_plan(panel_expressions, alpha_batch_plan_context(ctx, panel_expressions))
    if result is None:
        raise RuntimeError("factor expression has no Alpha Rust execution plan; planner returned no output")
    return result


def alpha_plan_identity(expressions: list[FactorExpr]) -> tuple[tuple, ...]:
    alpha_expressions = tuple(
        lowered if lowered is not None else expression
        for expression, lowered in zip(
            expressions, lower_alpha_host_expressions(expressions), strict=True,
        )
    )
    return tuple(node._structural_key() for node in _walk(alpha_expressions))


def _input_binding_blockers(
    expression: FactorExpr, ctx: EvaluateContext | None,
) -> tuple[str, ...]:
    unsupported: list[str] = []
    source = getattr(ctx, 'source', None)

    def stop_input_boundaries(node):
        # Adjustment ratios are not runtime inputs when the exact frozen
        # Bundle column is reused; other adjustment plans are diagnosed below.
        return isinstance(node, (ContinuousAdjustmentExpr, AlphaTermStructureExpr))

    for node in walk_expression(expression, skip_children=stop_input_boundaries):
        if isinstance(node, ContinuousAdjustmentExpr):
            if matches_precomputed_adjustment(node, ctx):
                bundle_data = node.bundle_adjusted_data
                if (
                    isinstance(bundle_data, ColumnRef)
                    and isinstance(bundle_data.column, DataColumnRef)
                    and not callable(getattr(source, 'resolve_data_column_ref', None))
                ):
                    unsupported.append("source-bound Bundle DataColumnRef")
            elif not callable(getattr(ctx, "resolve_adjustment_rolls", None)):
                if getattr(ctx, "execution_mode", "backtest") in {"paper", "live"}:
                    unsupported.append(
                        "precomputed adjusted Bundle columns are backtest-only; "
                        "paper/live execution uses the Alpha/Nautilus native stream"
                    )
                else:
                    unsupported.append(
                        "Alpha batch plan cannot execute this adjustment expression; "
                        "use the Alpha/Nautilus plan or an exact precomputed backtest column"
                    )
        elif isinstance(node, ColumnRef) and isinstance(node.column, DataColumnRef):
            if not callable(getattr(source, 'resolve_data_column_ref', None)):
                unsupported.append("source-bound Bundle DataColumnRef")
    return tuple(dict.fromkeys(unsupported))


def unsupported_alpha_plan_nodes(
    expression: FactorExpr,
    ctx: EvaluateContext | None = None,
) -> tuple[str, ...]:
    if unsupported := _input_binding_blockers(expression, ctx):
        return unsupported

    # Alpha owns the canonical expression graph and its executable node set.
    # Lower only TradeResearch's source/window adapters before asking Alpha;
    # there is no local operator whitelist or Python evaluation fallback.
    lowered = lower_alpha_host_expression(expression, ctx)
    from alpha.factor.compiler.inspect import plan_blockers

    if lowered is None:
        blockers = plan_blockers(expression, execution="batch")
        return blockers or (type(expression).__name__,)
    return plan_blockers(lowered, execution="batch")
