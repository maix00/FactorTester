"""Execution context shared by factor definitions and evaluation sessions."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any


# Kept independent from the session implementation so importing factor
# definitions does not load the evaluation runtime graph.
_active_evaluation_session: ContextVar[Any | None] = ContextVar(
    "_active_evaluation_session", default=None,
)
_active_user_prefix: ContextVar[str] = ContextVar(
    "_active_user_prefix", default="$COMMON"
)
