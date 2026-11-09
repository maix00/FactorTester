"""Factor history requirements shared by research and execution adapters.

This module reads definition metadata; it neither schedules events nor executes
factor mathematics. Native execution warm-up remains owned by Alpha.
"""

from __future__ import annotations
from collections.abc import Iterable
from typing import Any, cast
import pandas as pd


def _zero_warmup() -> pd.Timedelta:
    return pd.Timedelta(0)


def parse_warmup_window(value: Any) -> pd.Timedelta:
    if value is None or str(value).strip() == "":
        return _zero_warmup()
    value_text = str(value).strip()
    if value_text.endswith("d"):
        value_text = f"{value_text[:-1]}D"
    try:
        delta = pd.Timedelta(value_text)
    except Exception as exc:
        raise ValueError(
            f"invalid fixed warmup_window={value!r}; expected a time value such as '30min' or '5d'"
        ) from exc
    if pd.isna(delta):
        raise ValueError(
            f"invalid fixed warmup_window={value!r}; expected a concrete time value"
        )
    if delta < pd.Timedelta(0):
        raise ValueError(f"warmup_window must be non-negative, got {value!r}")
    return cast(pd.Timedelta, delta)


def auto_warmup_window(factor: Any) -> pd.Timedelta | None:
    """Infer expression warm-up for constant time-valued rolling/shift windows."""
    for obj in _factor_warmup_candidates(factor):
        if obj is None:
            continue
        required = getattr(obj, "required_warmup_window", None) or getattr(
            obj, "required_lookback", None
        )
        if callable(required):
            value = required()
            if value is None or str(value).strip() == "":
                continue
            return parse_warmup_window(value)
        if required is not None:
            if str(required).strip() == "":
                continue
            return parse_warmup_window(required)
        inferred = _infer_expr_warmup_window(obj)
        if inferred is not None:
            return inferred
    return None


def _factor_warmup_candidates(factor: Any) -> tuple[Any, ...]:
    """Return the resolved factor and its expression representations."""
    out: list[Any] = []
    seen: set[int] = set()

    def add(obj: Any) -> None:
        if obj is None:
            return
        obj_id = id(obj)
        if obj_id in seen:
            return
        seen.add(obj_id)
        out.append(obj)

    add(factor)
    for attr in ("expression", "_expr", "_source_expr", "_func_expr"):
        try:
            add(getattr(factor, attr, None))
        except Exception:
            continue
    return tuple(out)


def _infer_expr_warmup_window(
    expr: Any, seen: set[int] | None = None
) -> pd.Timedelta | None:
    # ``seen`` remains an accepted compatibility argument for callers that
    # used the old recursive helper.  The shared contract owns memoization so
    # a DAG with a reused nested node cannot accidentally lose a serial path.
    del seen
    # ``auto_warmup_window`` also probes wrapper objects such as Factor before
    # reaching their ``_expr`` attribute.  A wrapper with no expression-shaped
    # operands must not look like a resolved zero-window factor, otherwise the
    # probe would stop before inspecting the actual expression.
    if not _expr_operands(expr) and not hasattr(expr, "_structural_key"):
        return None
    from alpha.factor import infer_expression_lookback

    contract = infer_expression_lookback(
        expr,
        resolve_window=_expr_window_to_timedelta,
        zero=_zero_warmup(),
        add=lambda left, right: left + right,
    )
    return contract.warmup


def _expr_operands(expr: Any) -> tuple[Any, ...]:
    operands = getattr(expr, "_operands", None)
    if operands is None:
        operands = getattr(expr, "operands", ())
    if operands is None:
        return ()
    try:
        return tuple(cast(Iterable[Any], operands))
    except TypeError:
        return ()


def _expr_window_to_timedelta(expr: Any) -> pd.Timedelta | None:
    value = getattr(expr, "value", expr)
    if isinstance(value, (int, float)):
        return None
    freq_value = getattr(value, "value", None)
    if isinstance(freq_value, pd.Timedelta):
        return cast(pd.Timedelta, freq_value)
    try:
        return parse_warmup_window(value)
    except ValueError:
        return None


def _max_timedelta(values: Any) -> pd.Timedelta | None:
    concrete = [value for value in values if value is not None]
    return max(concrete) if concrete else None
