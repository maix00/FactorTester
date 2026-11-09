"""TradeResearch source and presentation adapter for Alpha term operators."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from alpha.factor import (
    ColumnRef as AlphaColumnRef,
    TERM_DEPTH_OPS,
    TERM_PAIR_OPS,
    TERM_RANK_OPS,
    TermStructureExpr as AlphaTermStructureExpr,
)

from tools.data.types import DataColumn, DataColumnRef
from tools.factors.host.expression import FactorExpr, TradeResearchFactorExpr
from tools.factors.host.refs import _to_expr


_ADJUSTED_TO_RAW = {
    DataColumn.OPEN_ADJUSTED: DataColumn.OPEN,
    DataColumn.HIGH_ADJUSTED: DataColumn.HIGH,
    DataColumn.LOW_ADJUSTED: DataColumn.LOW,
    DataColumn.CLOSE_ADJUSTED: DataColumn.CLOSE,
}


def _column_token(value: Any) -> Any:
    """Resolve TradeResearch column identity before it enters Alpha's node."""
    if isinstance(value, AlphaColumnRef):
        value = value.column
    if isinstance(value, DataColumnRef):
        raise ValueError(
            "term-structure operators do not yet support source-bound Bundle "
            "data columns; select a native DataColumn or add a source adapter"
        )
    if isinstance(value, DataColumn):
        return _ADJUSTED_TO_RAW.get(value, value).name
    if isinstance(value, str):
        token = value.strip()
        if not token:
            raise ValueError("term-structure column must be non-empty")
        try:
            column = DataColumn[token.upper()]
        except KeyError:
            try:
                column = DataColumn(token.upper())
            except ValueError:
                return token
        return _ADJUSTED_TO_RAW.get(column, column).name
    if hasattr(value, "alias") and hasattr(value, "default_value"):
        return _to_expr(value)
    if isinstance(value, FactorExpr):
        return value
    return value


def _field_alias(value: Any, *, column: bool = False) -> str:
    if column:
        if isinstance(value, AlphaColumnRef):
            value = value.column
        if isinstance(value, DataColumn):
            return value.value
        if isinstance(value, DataColumnRef):
            return value.column_key
    if callable(getattr(value, "_get_alias", None)):
        return value._get_alias()
    if hasattr(value, "alias"):
        return str(value.alias)
    return str(getattr(value, "value", value))


class TermStructureExprAdapter(TradeResearchFactorExpr, AlphaTermStructureExpr):
    """Host evaluation boundary around Alpha's serializable term node.

    Term ranks, column parameter binding, graph identity, and the Rust operator
    belong to Alpha. This adapter only keeps TradeResearch's Product-backed
    batch data reader available for its historical authoring API.
    """

    def __init__(
        self,
        op: str,
        *,
        near_rank: Any = 0,
        far_rank: Any = 1,
        depth: Any = 4,
        column: Any = "CLOSE",
    ) -> None:
        column_alias = _field_alias(column, column=True)
        AlphaTermStructureExpr.__init__(
            self,
            op,
            near_rank=_to_expr(near_rank) if not isinstance(near_rank, (int, float)) else near_rank,
            far_rank=_to_expr(far_rank) if not isinstance(far_rank, (int, float)) else far_rank,
            depth=_to_expr(depth) if not isinstance(depth, (int, float)) else depth,
            column=_column_token(column),
        )
        self._term_column_alias = column_alias

    @property
    def op_name(self) -> str:
        return self.op.upper()

    def _get_alias(self) -> str:
        if self.op in TERM_PAIR_OPS:
            return (
                f"{self.op}_{self._term_column_alias}_"
                f"{_field_alias(self.near_rank)}_{_field_alias(self.far_rank)}"
            )
        elif self.op in TERM_RANK_OPS:
            values = (_field_alias(self.near_rank), self._term_column_alias)
        else:
            values = (_field_alias(self.depth), self._term_column_alias)
        return f"{self.op}_{'_'.join(values)}"

    def _structural_key(self) -> tuple:
        return AlphaTermStructureExpr._structural_key(self)

    def _presentation_fields(self):
        def constant(value: Any, display: str | None = None):
            result = SimpleNamespace(
                value=value,
                display_column_name=display or str(value),
                _presentation_kind="ConstExpr",
                _structural_key=lambda: ("term-argument", value),
            )
            result._presentation_fields = lambda: (
                "ConstExpr",
                {"value": value, "display_column_name": display or str(value)},
            )
            return result

        column_operand = (
            self.column
            if callable(getattr(self.column, "_structural_key", None))
            else self._term_column_alias
        )
        if self.op in TERM_PAIR_OPS:
            values = (self.near_rank, self.far_rank, column_operand)
        elif self.op in TERM_RANK_OPS:
            values = (self.near_rank, column_operand)
        else:
            values = (self.depth, column_operand)
        operands = tuple(
            value if callable(getattr(value, "_structural_key", None))
            else constant(value, self._term_column_alias if index == len(values) - 1 else None)
            for index, value in enumerate(values)
        )
        return "TermStructureExpr", {"op": self.op, "operands": operands}

    def resolve(self, *args, **kwargs) -> "TermStructureExprAdapter":
        def bind(value):
            if callable(getattr(value, "resolve", None)):
                return value.resolve(*args, **kwargs)
            return value

        column = _column_token(bind(self.column))
        expression = TermStructureExprAdapter(
            self.op,
            near_rank=bind(self.near_rank),
            far_rank=bind(self.far_rank),
            depth=bind(self.depth),
            column=column,
        )
        expression._term_column_alias = self._term_column_alias
        from alpha.factor.annotations import copy_annotation

        return copy_annotation(self, expression)


def _term(op: str, near: Any, far: Any, depth: Any, column: Any) -> TermStructureExprAdapter:
    return TermStructureExprAdapter(
        op, near_rank=near, far_rank=far, depth=depth, column=column,
    )


def term_spread(near_rank: Any = 0, far_rank: Any = 1, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_spread", near_rank, far_rank, 0, column)


def term_ratio(near_rank: Any = 0, far_rank: Any = 1, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_ratio", near_rank, far_rank, 0, column)


def term_log_ratio(near_rank: Any = 0, far_rank: Any = 1, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_log_ratio", near_rank, far_rank, 0, column)


def term_contango(near_rank: Any = 0, far_rank: Any = 1, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_contango", near_rank, far_rank, 0, column)


def term_carry_annualized(near_rank: Any = 0, far_rank: Any = 1, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_carry_annualized", near_rank, far_rank, 0, column)


def term_slope_segment(near_rank: Any = 0, far_rank: Any = 1, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_slope_segment", near_rank, far_rank, 0, column)


def term_slope(depth: Any = 4, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_slope", 0, 1, depth, column)


def term_curvature(depth: Any = 4, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_curvature", 0, 1, depth, column)


def term_rank_value(rank: Any = 0, column: Any = DataColumn.CLOSE) -> TermStructureExprAdapter:
    return _term("term_rank_value", rank, 0, 0, column)


__all__ = [
    "TermStructureExprAdapter",
    "term_carry_annualized",
    "term_contango",
    "term_curvature",
    "term_log_ratio",
    "term_rank_value",
    "term_ratio",
    "term_slope",
    "term_slope_segment",
    "term_spread",
]
