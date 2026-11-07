"""Compatibility facade for planning moved to the Job domain."""

from __future__ import annotations

from importlib import import_module
from typing import Any


_implementation = import_module("server.jobs.planning.research_execution")

__all__ = ["build_execution_plan", "verify_execution_plan"]


def __getattr__(name: str) -> Any:
    try:
        return getattr(_implementation, name)
    except AttributeError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
