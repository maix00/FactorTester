"""Validation for opt-in research-run profiling options."""

from __future__ import annotations

from typing import Any


def normalize_performance_profile(value: Any) -> dict[str, Any] | None:
    if value is None or value is False:
        return None
    if not isinstance(value, dict):
        raise ValueError("performance_profile must be an object")
    kind = str(value.get("kind") or "").strip()
    if kind != "cumulative_flow":
        raise ValueError("performance_profile.kind must be cumulative_flow")
    raw_minimum = value.get("min_total_ms", 1000.0)
    if isinstance(raw_minimum, bool):
        raise ValueError("performance_profile.min_total_ms must be non-negative")
    try:
        minimum = float(raw_minimum)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "performance_profile.min_total_ms must be non-negative"
        ) from exc
    if minimum < 0:
        raise ValueError("performance_profile.min_total_ms must be non-negative")
    return {"kind": kind, "min_total_ms": minimum}


def normalize_margin_execution_profile(value: Any) -> dict[str, Any] | None:
    if value is None or value is False:
        return None
    if value is True:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("margin_execution_profile must be an object")
    kind = str(value.get("kind") or "cumulative").strip()
    if kind != "cumulative":
        raise ValueError("margin_execution_profile.kind must be cumulative")
    minimum = float(value.get("min_total_ms", 0.0))
    if minimum < 0:
        raise ValueError("margin_execution_profile.min_total_ms must be non-negative")
    return {"kind": kind, "min_total_ms": minimum}
