"""Freeze Alpha factor roots and source-bound inputs for Nautilus replay."""
from __future__ import annotations

import json
from typing import Any

from tools.data.types.time_freq import DataFreq
from .factor_planning.signal_inputs import (
    MAX_CONTINUOUS_FUTURE_PARAMS_BYTES,
    _native_signal_bar_inputs,
)

def _frozen_shared_plan(
    bindings, refs, products, calendar, *,
    factor_mode=None, source_freq=DataFreq.MIN1,
):
    if not bindings or set(refs) != set(bindings) or "signal" not in bindings:
        raise ValueError("factor roles must exactly bind frozen refs and include signal")
    expressions = {}
    for role, expression in bindings.items():
        ref = refs[role]
        if ref in expressions and expressions[ref].semantic_fingerprint() != expression.semantic_fingerprint():
            raise ValueError("one frozen factor ref resolved to conflicting expressions")
        expressions[ref] = expression
    spec,output_by_ref=_compile_frozen_roots(
        expressions, products, calendar,
        source_freq=source_freq,
        factor_mode=factor_mode,
    )
    return spec, {role: output_by_ref[ref] for role, ref in refs.items()}


def _compile_frozen_roots(
    expressions, products, calendar, *, source_freq=DataFreq.MIN1,
    factor_mode=None,
):
    from alpha.factor import FactorExpr
    from alpha.factor.compiler.spec import to_plan_spec

    roots = list(expressions.values())
    if not roots or any(not isinstance(expression, FactorExpr) for expression in roots):
        raise ValueError("Nautilus backtests require Alpha-owned FactorExpr roots")
    spec = to_plan_spec(
        roots, products=products, factor_mode=factor_mode,
        source_freq=source_freq,
    )
    if spec is None:
        raise ValueError("Alpha cannot serialize the frozen factor roots to a Rust plan")
    outputs = spec.get("outputs")
    if not isinstance(outputs, list) or len(outputs) != len(expressions):
        raise ValueError("Alpha Rust plan output slots do not match the frozen factor roots")
    if not spec["columns"]:
        # Term-only and constant-only factors still advance on Nautilus Bar
        # clocks. Bind one clock field without making it a factor dependency.
        spec["columns"] = ["CLOSE"]
        spec["column_refs"] = [None]
        spec["column_reuse_policies"] = [None]
        spec["column_streams"] = [-1]
    aliases = {
        "O": "OPEN", "OPEN_ADJUSTED": "OPEN", "OA": "OPEN",
        "H": "HIGH", "HIGH_ADJUSTED": "HIGH", "HA": "HIGH",
        "L": "LOW", "LOW_ADJUSTED": "LOW", "LA": "LOW",
        "C": "CLOSE", "CLOSE_ADJUSTED": "CLOSE", "CA": "CLOSE",
        "V": "VOLUME",
    }
    supported = {"OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"}
    native_fields = []
    for name, reference in zip(
        spec["columns"], spec.get("column_refs", [None] * len(spec["columns"])),
        strict=True,
    ):
        value = name
        if reference is not None:
            token = str(
                reference.get("native_column")
                or reference.get("factor_name_token")
                or reference.get("source_column")
                or name
            ).upper()
            value = aliases.get(token, token)
        else:
            value = aliases.get(str(value).upper(), str(value).upper())
        if value not in supported:
            raise ValueError(
                f"factor input {name!r} has no Nautilus Bar field mapping; "
                "declare a source adapter that projects this value into OHLCV"
            )
        native_fields.append(value)
    spec["columns"] = native_fields
    # Downstream scope_plan_outputs addresses the plan's ``outputs`` array,
    # so retain each frozen root's output-array position, not its node index.
    return spec, {ref: index for index, ref in enumerate(expressions)}


def _append_signal_schedule_outputs(spec, slots, factor_refs, schedule, calendar):
    """Append Alpha Signal nodes on the frozen trading-session event clock."""
    if hasattr(schedule, "manifest"):
        schedule = schedule.manifest()
    if not isinstance(schedule, dict):
        raise ValueError("frozen signal schedule must be an object")
    sessions = tuple(getattr(calendar, "sessions", ()))
    if not sessions:
        raise ValueError("frozen signal schedule requires a source-backed session calendar")
    try:
        import pandas as pd

        frequency = str(schedule.get("frequency"))
        parse_frequency = (
            frequency[:-1] + "D" if frequency.lower().endswith("d") else frequency
        )
        interval = int(pd.Timedelta(parse_frequency).value)
    except (TypeError, ValueError) as error:
        raise ValueError("frozen signal frequency must be a positive fixed duration") from error
    if interval <= 0:
        raise ValueError("frozen signal frequency must be a positive fixed duration")
    basepoint = str(schedule.get("basepoint") or "last")
    anchor = str(schedule.get("scope_anchor") or "end")
    if basepoint not in {"last", "first"} or anchor not in {"start", "end"}:
        raise ValueError("frozen signal schedule has an unsupported basepoint or anchor")
    if schedule.get("daily_basepoint") not in (None, "") or schedule.get("end_session_skip"):
        raise ValueError("frozen signal schedule includes an unsupported session override")

    calendar_rows = []
    for session in sessions:
        start, end = int(session.start_ns), int(session.end_ns)
        if end <= start:
            raise ValueError("frozen signal calendar contains an invalid session")
        first = (
            end - ((end - start) // interval) * interval
            if anchor == "end" else -(-start // interval) * interval
        )
        calendar_rows.append([start, end, first])

    wrapped: dict[int, int] = {}
    for ref in dict.fromkeys(factor_refs):
        if ref not in slots:
            raise ValueError(f"signal schedule references an unknown factor output: {ref}")
        source_slot = slots[ref]
        if source_slot in wrapped:
            slots[ref] = wrapped[source_slot]
            continue
        node = {
            "kind": "signal",
            "child": spec["outputs"][source_slot],
            "signal_ns": interval,
            "basepoint": basepoint,
            "scope_anchor": anchor,
            "include_current": True,
            "partial": "drop",
            "sessions": calendar_rows,
        }
        output_slot = len(spec["outputs"])
        spec["nodes"].append(node)
        spec.setdefault("keys", []).append(json.dumps(node, sort_keys=True))
        spec["outputs"].append(len(spec["nodes"]) - 1)
        wrapped[source_slot] = output_slot
        slots[ref] = output_slot
    return spec, slots


def _source_frequency(opened):
    """Use the frozen catalog clocks, never assume that a Bar is one minute."""
    import pandas as pd
    from nautilus_trader.model import BarType

    intervals = set()
    for product, row in opened.items():
        bar_type = BarType.from_str(str(row[2]['bar_type']))
        if not bar_type.spec.is_time_aggregated():
            raise ValueError(f'{product}: factor replay requires a time-aggregated Bar type')
        intervals.add(int(bar_type.spec.get_interval_ns()))
    if len(intervals) != 1 or next(iter(intervals)) <= 0:
        raise ValueError('shared factor replay requires a single positive Bar frequency')
    return DataFreq(pd.Timedelta(next(iter(intervals)), unit='ns'))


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


