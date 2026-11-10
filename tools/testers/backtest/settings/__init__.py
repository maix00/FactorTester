"""Backtest setting declarations and adapters for executable module fields.

Keep imports lazy because the shared settings package imports this module while
building its application registry.
"""

from typing import Any


def register_group_test_settings(app: Any) -> None:
    from .group import register_group_test_settings as register

    register(app)

__all__ = [
    "register_group_test_settings",
]
