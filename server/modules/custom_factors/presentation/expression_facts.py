"""Compact, source-free facts derived from Alpha expression trees."""

from __future__ import annotations

from alpha.factor import ColumnRef
from alpha.factor.annotations import children
from tools.data.types import DataColumn


def fixed_column_refs(expr: object | None) -> list[str]:
    """Return distinct column tokens in first-appearance order.

    Alpha's annotation walker understands the expression shape without
    evaluating it. The class-name check keeps stored FactorTester definitions
    readable while they are being migrated to Alpha's public FactorFamily API.
    """
    if expr is None:
        return []
    values: list[str] = []
    seen_values: set[str] = set()
    seen_nodes: set[int] = set()
    stack = [expr]
    while stack:
        node = stack.pop()
        marker = id(node)
        if marker in seen_nodes:
            continue
        seen_nodes.add(marker)
        if isinstance(node, ColumnRef) or type(node).__name__ == 'ColumnRef':
            column = getattr(node, 'column', None)
            value = (
                column.value
                if isinstance(column, DataColumn)
                else str(column)
            )
            if value not in seen_values:
                seen_values.add(value)
                values.append(value)
            continue
        stack.extend(reversed(tuple(children(node))))
    return values
