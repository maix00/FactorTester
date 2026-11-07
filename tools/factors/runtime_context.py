"""Execution context shared by factor definitions and legacy task adapters."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any


# Kept independent from FactorTester so importing factor definitions does not
# load the legacy task dispatcher and its complete runtime graph.
_active_tester: ContextVar[Any | None] = ContextVar("_active_tester", default=None)
_active_user_prefix: ContextVar[str] = ContextVar(
    "_active_user_prefix", default="$COMMON"
)
