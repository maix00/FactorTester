"""Collect Alpha adjustment and term inputs for source-bound replay."""
from __future__ import annotations

import json
from typing import Any

def _required_term_curve_columns(expressions) -> tuple[str, ...]:
    """Collect Alpha-owned term inputs before source-owned catalog staging."""
    from alpha.factor.operators.term_structure import TermStructureExpr as AlphaTermStructureExpr

    columns = set()
    seen = set()
    pending = list(expressions)
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, AlphaTermStructureExpr):
            columns.add(str(node.column))
        children = getattr(node, "_operands", ())
        if not children:
            children = getattr(node, "operands", ())
        pending.extend(item for item in children if item is not None)
    return tuple(sorted(columns))


def _adjustment_ratio_expressions(node) -> dict[str, Any]:
    """Read the typed Alpha ratio operands without walking inputs twice."""
    result = {}
    for role in ("ratio_numerator", "ratio_denominator"):
        expression = getattr(node, role, None)
        if expression is not None:
            result[role] = expression
    return result


def _walk_factor_nodes(expressions):
    """Walk Alpha-owned factor roots to freeze their typed source inputs."""
    pending = list(expressions)
    seen: set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        yield node
        children = getattr(node, "_operands", ())
        if not children:
            children = getattr(node, "operands", ())
        if not children:
            # Alpha compact nodes expose children through named fields.
            children = tuple(
                getattr(node, name)
                for name in (
                    "data", "left", "right", "condition", "when_true",
                    "when_false", "child", "operand",
                )
                if getattr(node, name, None) is not None
            )
        pending.extend(item for item in children if item is not None)


def _required_adjustment_input_plans(
    expressions, *, products: tuple[Any, ...] = (), factor_mode: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """Compile composite ratio inputs into Alpha-owned Rust plan specs."""
    def strip_runtime_keys(value):
        """Keep compatibility evaluator objects out of frozen JSON plans."""
        if isinstance(value, dict):
            return {
                key: strip_runtime_keys(item)
                for key, item in value.items()
                if key != "key_tuples"
            }
        if isinstance(value, list):
            return [strip_runtime_keys(item) for item in value]
        if isinstance(value, tuple):
            return tuple(strip_runtime_keys(item) for item in value)
        return value

    plans: dict[tuple[str, str, str], dict[str, Any]] = {}
    for node in _walk_factor_nodes(expressions):
        operator = getattr(node, "operator", None)
        manifest_method = getattr(operator, "manifest", None)
        if callable(manifest_method):
            manifest = manifest_method()
            if isinstance(manifest, dict):
                ratio_expressions = _adjustment_ratio_expressions(node)
                if ratio_expressions:
                    normalized_operator = dict(manifest)
                    normalized_operator["reuse_source_data"] = False
                    operator_key = json.dumps(
                        normalized_operator, sort_keys=True,
                        separators=(",", ":"), ensure_ascii=False,
                    )
                    for role, expression in ratio_expressions.items():
                        from alpha.factor import (
                            ColumnRef as AlphaColumnRef, FactorExpr,
                        )

                        if isinstance(expression, AlphaColumnRef):
                            continue
                        def serialize(*, products_for_plan):
                            if not isinstance(expression, FactorExpr):
                                raise TypeError("adjustment ratio inputs must be Alpha expressions")
                            from alpha.factor.compiler.spec import to_plan_spec

                            return to_plan_spec(
                                [expression], products=products_for_plan,
                                factor_mode=factor_mode,
                            )

                        try:
                            ratio_plan = serialize(products_for_plan=products)
                            # Product/category parameters are frozen for the
                            # exact signal series. Compile one-product variants
                            # so a roll evaluator never builds a product-wide
                            # matrix or mistakes another Bundle's equal product
                            # label for this series.
                            product_scoped = bool(
                                ratio_plan is not None
                                and any(node.get("kind") in {"product", "category"}
                                        for node in ratio_plan.get("nodes", ())
                                        if isinstance(node, dict))
                            )
                            plan_products = (
                                tuple(str(value) for value in products)
                                if product_scoped else ("",)
                            )
                            if not plan_products:
                                plan_products = ("",)
                        except (TypeError, ValueError, AttributeError) as error:
                            raise ValueError(
                                f"cannot serialize composite adjustment {role} input: {error}"
                            ) from error
                        for product_ref in plan_products:
                            try:
                                product_plan = (
                                    serialize(products_for_plan=(product_ref,))
                                    if product_scoped else ratio_plan
                                )
                            except (TypeError, ValueError, AttributeError) as error:
                                raise ValueError(
                                    f"cannot serialize composite adjustment {role} input "
                                    f"for {product_ref or 'all products'}: {error}"
                                ) from error
                            if product_plan is None:
                                raise ValueError(
                                    f"composite adjustment {role} input has no Alpha Rust plan"
                                )
                            product_plan = strip_runtime_keys(product_plan)
                            identity = (operator_key, role, product_ref)
                            definition = {
                                "operator": normalized_operator,
                                "role": role,
                                "selector": manifest.get(role),
                                "plan": product_plan,
                            }
                            if product_ref:
                                definition["product_ref"] = product_ref
                            previous = plans.get(identity)
                            if previous is not None and previous != definition:
                                raise ValueError(
                                    "one adjustment ratio selector has conflicting frozen plans"
                                )
                            plans[identity] = definition
    return tuple(plans[key] for key in sorted(plans))


def _required_adjustment_data_columns(
    expressions, *, adjustment_input_plans: tuple[dict[str, Any], ...] = (),
) -> tuple[dict[str, Any], ...]:
    """Freeze exact Bundle columns referenced by direct and composite adjustments."""
    references: dict[str, dict[str, Any]] = {}
    for node in _walk_factor_nodes(expressions):
        operator = getattr(node, "operator", None)
        manifest = getattr(operator, "manifest", None)
        if callable(manifest):
            value = manifest()
            if isinstance(value, dict):
                for name in (
                    "ratio_numerator_source_ref",
                    "ratio_denominator_source_ref",
                ):
                    encoded = value.get(name)
                    if encoded is None:
                        continue
                    try:
                        reference = json.loads(encoded)
                    except (TypeError, ValueError) as error:
                        raise ValueError(
                            f"adjustment {name} is not valid source-reference JSON"
                        ) from error
                    if not isinstance(reference, dict):
                        raise ValueError(f"adjustment {name} must be a source reference object")
                    identity = json.dumps(
                        reference, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=False,
                    )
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


def _required_adjustment_operators(expressions) -> tuple[dict[str, Any], ...]:
    """Freeze each Alpha-owned adjustment policy once across factor roots."""
    from alpha.factor.operators.adjustment import ContinuousAdjustmentOperator

    operators: dict[str, dict[str, Any]] = {}
    for node in _walk_factor_nodes(expressions):
        value = getattr(node, "operator", None)
        if isinstance(value, ContinuousAdjustmentOperator):
            manifest = value.manifest()
            manifest["reuse_source_data"] = False
            identity = json.dumps(
                manifest, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False,
            )
            operators[identity] = manifest
    return tuple(operators[key] for key in sorted(operators))
