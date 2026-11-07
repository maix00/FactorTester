"""Compatibility facade for Job process runners moved to dispatch."""

from __future__ import annotations

from importlib import import_module
from typing import Any


_implementation = import_module("server.jobs.dispatch.research_runners")

__all__ = [
    "run_factor_evaluation",
    "run_factor_type_analysis",
    "run_ic",
]


def __getattr__(name: str) -> Any:
    try:
        return getattr(_implementation, name)
    except AttributeError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
