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
