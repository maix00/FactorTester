"""Compile frozen Alpha roots and session signal clocks for Nautilus."""
from __future__ import annotations

import json

from tools.data.types.time_freq import DataFreq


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
    from alpha.factor.compiler import native_bar_field
    from alpha.factor.compiler.spec import to_plan_spec
    from tools.factors.adapters.alpha.expression import EvaluateContext
    from tools.factors.adapters.alpha.planning import lower_alpha_host_expressions

    roots = list(expressions.values())
    if not roots or any(not isinstance(expression, FactorExpr) for expression in roots):
        raise ValueError("Nautilus backtests require Alpha-owned FactorExpr roots")
    context = EvaluateContext(
        products=tuple(products), freq=source_freq, panel_timeline=calendar,
        execution_mode="incremental",
    )
    vendor_roots = lower_alpha_host_expressions(roots, context, preserve_adjustments=True)
    if any(root is None for root in vendor_roots):
        raise ValueError("Nautilus factor inputs cannot be bound to the frozen source grid")
    spec = to_plan_spec(
        vendor_roots, products=context.products, factor_mode=factor_mode,
        source_freq=source_freq, session_calendar=calendar,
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
    supported = {"OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"}
    native_fields = []
    for name, reference in zip(
        spec["columns"], spec.get("column_refs", [None] * len(spec["columns"])),
        strict=True,
    ):
        value = native_bar_field(name, reference)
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


def _append_signal_schedule_outputs(
    spec, slots, factor_refs, schedule, calendar, *, source_freq,
):
    """Append Alpha-owned Signal nodes on the frozen trading-session clock."""
    if hasattr(schedule, "manifest"):
        schedule = schedule.manifest()
    if not isinstance(schedule, dict):
        raise TypeError("frozen signal schedule must be an object")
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
    daily_basepoint = schedule.get("daily_basepoint") or None
    day_ns = int(pd.Timedelta(days=1).value)
    daily = interval % day_ns == 0
    if daily_basepoint and not daily:
        raise ValueError("daily_basepoint requires a whole-trading-day signal frequency")
    end_session_skip = schedule.get("end_session_skip", False)
    if not isinstance(end_session_skip, bool):
        raise TypeError("frozen end_session_skip must be a boolean")
    if daily and end_session_skip:
        raise ValueError("end_session_skip does not apply to daily signal schedules")

    end_session_gap_ns = schedule.get("end_session_gap_ns")
    if end_session_skip:
        if isinstance(end_session_gap_ns, bool) or not isinstance(end_session_gap_ns, int):
            raise ValueError("end_session_skip requires a frozen positive gap")
        if end_session_gap_ns <= 0:
            raise ValueError("end_session_skip requires a frozen positive gap")
        try:
            source_interval = int(pd.Timedelta(
                getattr(source_freq, "value", source_freq),
            ).value)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(
                "end_session_skip requires a frozen source Bar frequency",
            ) from error
        if source_interval <= 0 or interval % source_interval:
            raise ValueError(
                "end_session_skip requires signal frequency to be an integer "
                "multiple of the source Bar frequency",
            )
        gap = pd.Timedelta(end_session_gap_ns, unit="ns")
    else:
        gap = None

    from alpha.factor import ConstExpr, SignalAlign, scope_session, scope_trading_day
    from alpha.factor.compiler.plan_spec import build_signal_node

    scope = (
        scope_trading_day(sessions) if daily else scope_session(sessions)
    )
    expression = SignalAlign(
        ConstExpr(0.0), parse_frequency, scope=scope, basepoint=basepoint,
        scope_anchor=anchor, daily_basepoint=daily_basepoint,
        end_session_skip=end_session_skip, end_session_gap=gap,
        include_current=True, partial="drop",
    )

    scheduled_slots = dict(slots)
    wrapped: dict[int, int] = {}
    for ref in dict.fromkeys(factor_refs):
        if ref not in slots:
            raise ValueError(f"signal schedule references an unknown factor output: {ref}")
        source_slot = slots[ref]
        if source_slot in wrapped:
            scheduled_slots[ref] = wrapped[source_slot]
            continue
        child_node = spec["outputs"][source_slot]
        node = build_signal_node(
            expression,
            build=lambda _child, child_node=child_node: child_node,
            source_freq=source_freq,
            session_calendar=calendar,
        )
        if node is None:
            raise ValueError(
                "Alpha cannot compile the frozen signal schedule for this "
                "source calendar and frequency",
            )
        output_slot = len(spec["outputs"])
        spec["nodes"].append(node)
        spec.setdefault("keys", []).append(json.dumps(node, sort_keys=True))
        spec["outputs"].append(len(spec["nodes"]) - 1)
        wrapped[source_slot] = output_slot
        scheduled_slots[ref] = output_slot
    return spec, scheduled_slots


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
