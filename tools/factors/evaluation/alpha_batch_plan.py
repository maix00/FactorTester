"""Bridge TradeResearch inputs to Alpha's Rust time × product plan."""
from __future__ import annotations

import pandas as pd

from tools.data.types import DataColumnRef
from alpha.factor import (
    ConstExpr as AlphaConstExpr,
    ContinuousAdjustmentExpr,
    walk_expression,
)
from alpha.factor.operators.term_structure import TermStructureExpr as AlphaTermStructureExpr
from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.refs import ColumnRef, ConstExpr
from tools.factors.evaluation.alpha_host_lowering import (
    alpha_batch_plan_context, alpha_batch_plan_eligible,
    lower_alpha_host_expression,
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


def evaluate_alpha_batch_plan(expressions: list[FactorExpr], ctx: EvaluateContext) -> list[pd.DataFrame] | None:
    """Execute once for all products and outputs, sharing repeated subgraphs."""
    execution_mode = getattr(ctx, "execution_mode", "backtest")
    if execution_mode in {"paper", "live"}:
        raise RuntimeError(
            f"Rust panel plans are historical batch computations and cannot calculate "
            f"{execution_mode} signals; use the incremental Rust factor runtime"
        )
    if not expressions or any(isinstance(e, (ConstExpr, AlphaConstExpr)) for e in expressions) or (len(expressions)==1 and isinstance(expressions[0],ColumnRef)):
        return None
    alpha_expressions = [
        lower_alpha_host_expression(expression, ctx) for expression in expressions
    ]
    if all(
        expression is not None and alpha_batch_plan_eligible(expression)
        for expression in alpha_expressions
    ):
        # Eligibility is Alpha's semantic node check. Keep only source and
        # adjustment blockers that affect input binding.
        alpha_input_blockers = {
            "source-bound Bundle DataColumnRef",
            "precomputed adjusted Bundle columns are backtest-only; "
            "paper/live execution uses the Alpha/Nautilus native stream",
            "Alpha batch plan cannot execute this adjustment expression; "
            "use the Alpha/Nautilus plan or an exact precomputed backtest column",
        }
        if any(
            blocker in alpha_input_blockers
            for expression in alpha_expressions
            for blocker in unsupported_alpha_plan_nodes(expression, ctx)
        ):
            return None
        from alpha.factor.compiler import compile_plan

        planned = compile_plan(
            alpha_expressions, alpha_batch_plan_context(ctx, alpha_expressions),
        )
        return planned
    return None


def try_evaluate_alpha_batch_plan(expression: FactorExpr, ctx: EvaluateContext) -> pd.DataFrame | None:
    result = evaluate_alpha_batch_plan([expression], ctx)
    return None if result is None else result[0]


def alpha_plan_identity(expressions: list[FactorExpr]) -> tuple[tuple, ...]:
    from tools.factors.evaluation.alpha_host_lowering import (
        lower_alpha_host_expression,
    )
    alpha_expressions = tuple(
        lowered if (lowered := lower_alpha_host_expression(expression)) is not None
        else expression
        for expression in expressions
    )
    return tuple(node._structural_key() for node in _walk(alpha_expressions))


def _matches_precomputed_adjustment(
    expression: ContinuousAdjustmentExpr,
    ctx: EvaluateContext | None,
) -> bool:
    """Allow backtests to reuse a Bundle column only for identical semantics."""
    if getattr(ctx, "execution_mode", "backtest") != "backtest":
        return False
    operator = expression.operator.manifest()
    if operator.get("reuse_source_data") is not True:
        return False
    source = expression.bundle_adjusted_data
    if not isinstance(source, ColumnRef) or not isinstance(source.column, DataColumnRef):
        return False
    actual = dict(source.column.adjustment)
    expected = {
        key: value for key, value in operator.items()
        if key != "reuse_source_data"
    }
    required = {"method", "direction", "price_basis", "anchor"}
    known = {
        "state", "method", "direction", "price_basis", "anchor",
        "ratio_numerator", "ratio_denominator", "provenance", "schema_version",
    }
    if (
        actual.get("state") != "adjusted"
        or not required.issubset(expected)
        or set(actual) - known
        or set(expected) - known
        or any(not isinstance(expected.get(key), str) or not expected[key].strip()
               for key in required)
        or any(str(value) != "1" for value in (
            actual.get("schema_version", 1), expected.get("schema_version", 1),
        ))
    ):
        return False
    compared = required | {
        "ratio_numerator", "ratio_denominator", "provenance",
    }
    return all(actual.get(key) == expected.get(key) for key in compared)


def unsupported_alpha_plan_nodes(
    expression: FactorExpr,
    ctx: EvaluateContext | None = None,
) -> tuple[str, ...]:
    unsupported: list[str] = []
    source = getattr(ctx, 'source', None)

    def stop_input_boundaries(node):
        # Adjustment ratios are not runtime inputs when the exact frozen
        # Bundle column is reused; other adjustment plans are diagnosed below.
        return isinstance(node, (ContinuousAdjustmentExpr, AlphaTermStructureExpr))

    for node in walk_expression(expression, skip_children=stop_input_boundaries):
        if isinstance(node, ContinuousAdjustmentExpr):
            if _matches_precomputed_adjustment(node, ctx):
                bundle_data = node.bundle_adjusted_data
                if (
                    isinstance(bundle_data, ColumnRef)
                    and isinstance(bundle_data.column, DataColumnRef)
                    and not callable(getattr(source, 'resolve_data_column_ref', None))
                ):
                    unsupported.append("source-bound Bundle DataColumnRef")
            else:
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
    if unsupported:
        return tuple(dict.fromkeys(unsupported))

    # Alpha owns the canonical expression graph and its executable node set.
    # Lower only TradeResearch's source/window adapters before asking Alpha;
    # there is no local operator whitelist or Python evaluation fallback.
    lowered = lower_alpha_host_expression(expression, ctx)
    from alpha.factor.compiler.inspect import plan_blockers

    if lowered is None:
        blockers = plan_blockers(expression, execution="batch")
        return blockers or (type(expression).__name__,)
    return plan_blockers(lowered, execution="batch")
