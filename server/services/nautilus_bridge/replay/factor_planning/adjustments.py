"""Collect Alpha adjustment and term inputs for source-bound replay."""
from __future__ import annotations

import json
from typing import Any

def _required_term_curve_columns(expressions) -> tuple[str, ...]:
    """Collect Alpha-owned term inputs before source-owned catalog staging."""
    from alpha.factor import walk_expression
    from alpha.factor.operators.term_structure import TermStructureExpr as AlphaTermStructureExpr

    columns = set()
    seen = set()
    for expression in expressions:
        for node in walk_expression(expression):
            if id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, AlphaTermStructureExpr):
                columns.add(str(node.column))
    return tuple(sorted(columns))


def adjustment_planning_roots(expressions, *, factor_mode: str | None) -> tuple:
    """Expose the Alpha expressions behind native adjusted-column aliases."""
    from alpha.factor import walk_expression
    from alpha.factor.operators.adjustment import reusable_bundle_column
    from tools.factors.adapters.alpha.refs import ColumnRef

    def reuses_bundle(node):
        return reusable_bundle_column(node, factor_mode=factor_mode) is not None

    roots = list(expressions)
    seen: set[int] = set()
    for expression in roots:
        for node in walk_expression(expression, skip_children=reuses_bundle):
            if id(node) in seen:
                continue
            seen.add(id(node))
            if isinstance(node, ColumnRef) and str(getattr(node.column, "name", "")).endswith("_ADJUSTED"):
                resolved = node.resolve()
                if resolved is not node:
                    roots.append(resolved)
    return tuple(roots)


def _required_adjustment_input_plans(
    expressions, *, products: tuple[Any, ...] = (), factor_mode: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """Delegate adjustment-expression planning to its Alpha owner."""
    from alpha.factor import adjustment_input_plan_specs

    return adjustment_input_plan_specs(
        expressions, products=products, factor_mode=factor_mode,
    )


def _required_adjustment_data_columns(
    expressions, *, adjustment_input_plans: tuple[dict[str, Any], ...] = (),
    factor_mode: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """Freeze exact Bundle columns referenced by direct and composite adjustments."""
    references: dict[str, dict[str, Any]] = {}
    for value in _required_adjustment_operators(expressions, factor_mode=factor_mode):
        for name in ("ratio_numerator_source_ref", "ratio_denominator_source_ref"):
            encoded = value.get(name)
            if encoded is None:
                continue
            try:
                reference = json.loads(encoded)
            except (TypeError, ValueError) as error:
                raise ValueError(f"adjustment {name} is not valid source-reference JSON") from error
            if not isinstance(reference, dict):
                raise ValueError(f"adjustment {name} must be a source reference object")
            identity = json.dumps(reference, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            references[identity] = reference

    def collect_plan_columns(plan: object) -> None:
        if not isinstance(plan, dict):
            return
        for reference in plan.get("column_refs", ()):
            if not isinstance(reference, dict):
                continue
            identity = json.dumps(
                reference, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False,
            )
            references[identity] = reference
        for nested in plan.get("adjustment_input_plans", ()):
            if isinstance(nested, dict):
                collect_plan_columns(nested.get("plan"))

    for definition in adjustment_input_plans:
        collect_plan_columns(definition.get("plan"))
    return tuple(references[key] for key in sorted(references))


def _required_adjustment_operators(expressions, *, factor_mode: str | None = None) -> tuple[dict[str, Any], ...]:
    """Freeze Alpha-owned adjustment policies through Alpha's planner."""
    from alpha.factor import adjustment_operator_manifests

    return adjustment_operator_manifests(expressions, factor_mode=factor_mode)
