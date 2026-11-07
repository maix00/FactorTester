"""Serialize Alpha expressions into the custom factor editor's graph format."""

from __future__ import annotations

from enum import Enum
from typing import Any

from alpha.factor.annotations import children

from tools.data.types import DataColumn

from .operator_catalog import operator_category, visual_composite_key


def factor_expr_to_visual_graph(expr: object | None) -> dict[str, Any] | None:
    """Convert a factor expression to the frontend visual graph format."""
    if expr is None:
        return None

    serializer = _VisualGraphSerializer()
    root_id = serializer.emit(expr)
    if root_id is None:
        return None
    return_id = serializer.add_node(
        key="Return",
        cat="output",
        label="return",
        inputs=[root_id],
        params={},
    )
    return {
        "nodes": serializer.nodes,
        "root_id": return_id,
        "next_id": serializer.next_id,
    }


class _VisualGraphSerializer:
    def __init__(self) -> None:
        self.nodes: list[dict[str, Any]] = []
        self.next_id = 1
        self._seen: dict[tuple, int] = {}

    def emit(self, expr: object | None) -> int | None:
        if expr is None:
            return None
        key = self._expr_cache_key(expr)
        if key is not None and key in self._seen:
            return self._seen[key]

        kind = type(expr).__name__
        if kind == "ParamRef":
            node_id = self.add_param_ref(expr)
        elif kind == "ConstExpr":
            node_id = self.add_const(getattr(expr, "value", None))
        elif kind == "ColumnRef":
            node_id = self.add_column_ref(getattr(expr, "column", None))
        elif kind == "ShiftOp":
            data = getattr(expr, "data", getattr(expr, "operand", None))
            periods = getattr(expr, "periods", None)
            node_id = self.add_op(
                "shift",
                "ts",
                "shift",
                [self.emit(data), self.emit_value(periods)],
                expr,
            )
        elif kind in {"RollingOp", "RollingPairOp"}:
            node_id = self.add_rolling_op(expr)
        elif kind in {"CrossSectionalExpr", "CrossSectionalOp"}:
            node_id = self.add_cross_sectional_op(expr)
        elif kind in {"TermStructureExpr", "TermStructureOp"}:
            node_id = self.add_term_structure_op(expr)
        elif kind == "CompositeExpr":
            op = str(getattr(expr, "op", ""))
            visual_key = visual_composite_key(op)
            node_id = self.add_op(
                visual_key,
                operator_category(visual_key),
                visual_key,
                [self.emit(child) for child in getattr(expr, "operands", ())],
                expr,
            )
        else:
            visual_key = str(getattr(expr, "op", kind))
            node_id = self.add_op(
                visual_key,
                operator_category(visual_key),
                visual_key,
                [self.emit(child) for child in children(expr)],
                expr,
            )

        if key is not None:
            self._seen[key] = node_id
        return node_id

    def add_rolling_op(self, expr: object) -> int:
        op = str(getattr(expr, "op", ""))
        key = op if op.startswith("rolling_") else f"rolling_{op}"
        operands = tuple(getattr(expr, "operands", ()))
        if type(expr).__name__ == "RollingPairOp":
            data = [
                getattr(expr, "left", operands[0] if operands else None),
                getattr(expr, "right", operands[1] if len(operands) > 1 else None),
            ]
        elif hasattr(expr, "data"):
            data = [expr.data]
        else:
            start = int(getattr(expr, "_data_start", 1))
            count = int(getattr(expr, "_n_data", max(0, len(operands) - start)))
            data = list(operands[start : start + count])
        window = getattr(expr, "window", operands[0] if operands else None)
        return self.add_op(
            key,
            "ts",
            key,
            [*(self.emit(item) for item in data), self.emit_value(window)],
            expr,
        )

    def add_cross_sectional_op(self, expr: object) -> int:
        operands = tuple(getattr(expr, "operands", ()))
        if not operands:
            operand = getattr(expr, "operand", None)
            mask = getattr(expr, "mask", None)
            operands = (operand,) if mask is None else (operand, mask)
        op = str(getattr(expr, "op", type(expr).__name__))
        return self.add_op(
            op,
            "cs",
            op,
            [self.emit(item) for item in operands],
            expr,
        )

    def add_term_structure_op(self, expr: object) -> int:
        op = str(getattr(expr, "op", type(expr).__name__))
        operands = tuple(getattr(expr, "operands", ()))
        if not operands:
            column = getattr(expr, "column", "CLOSE")
            if op in {
                "term_spread",
                "term_ratio",
                "term_log_ratio",
                "term_contango",
                "term_carry_annualized",
                "term_slope_segment",
            }:
                values = (
                    getattr(expr, "near_rank", 0),
                    getattr(expr, "far_rank", 1),
                    column,
                )
            elif op == "term_rank_value":
                values = (getattr(expr, "near_rank", 0), column)
            else:
                values = (getattr(expr, "depth", 4), column)
            inputs = [
                self.add_column_ref(value)
                if index == len(values) - 1
                else self.add_const(value)
                for index, value in enumerate(values)
            ]
        else:
            inputs = [self.emit(item) for item in operands]
        return self.add_op(op, "termStructure", op, inputs, expr)

    def add_param_ref(self, expr: object) -> int:
        param = getattr(expr, "parameter", getattr(expr, "param", None))
        alias = getattr(param, "alias", "") or "P"
        param_type = _visual_param_type(param)
        key = (
            "FactorFreqParam" if param_type == "FactorFreqParam" else "DataColumnParam"
        )
        return self.add_node(
            key=key,
            cat="leaf",
            label=alias,
            inputs=[],
            params={
                "alias": alias,
                "type": param_type,
                "default_value": _serialize_param_default(param),
                "locked": key == "FactorFreqParam",
            },
        )

    def add_column_ref(self, column: Any) -> int:
        value = _column_token(column)
        return self.add_node(
            key="DataColumnParam",
            cat="leaf",
            label=value,
            inputs=[],
            params={"alias": value, "type": "DataColumnParam", "default_value": value},
        )

    def add_const(self, value: Any) -> int:
        return self.add_node(
            key="Constant",
            cat="leaf",
            label="",
            inputs=[],
            params={"name": "", "value": _python_literal(value)},
        )

    def emit_value(self, value: Any) -> int | None:
        if value is None:
            return None
        if callable(getattr(value, "_structural_key", None)):
            return self.emit(value)
        return self.add_const(value)

    def add_op(
        self,
        key: str,
        cat: str,
        label: str,
        inputs: list[int | None],
        expr: object,
    ) -> int:
        params: dict[str, Any] = {}
        intermediate = self._intermediate_label(expr)
        if intermediate:
            params.update(
                intermediate_name=intermediate,
                intermediate_user_defined=True,
                intermediate_from_factor_expr=True,
            )
            label = intermediate
        return self.add_node(
            key=key,
            cat=cat,
            label=label,
            inputs=[item for item in inputs if item is not None],
            params=params,
        )

    def add_node(
        self,
        key: str,
        cat: str,
        label: str,
        inputs: list[int],
        params: dict[str, Any],
    ) -> int:
        node_id = self.next_id
        self.next_id += 1
        self.nodes.append(
            {
                "id": node_id,
                "key": key,
                "cat": cat,
                "label": label,
                "x": 0,
                "y": 0,
                "inputs": inputs,
                "params": params,
            }
        )
        return node_id

    @staticmethod
    def _intermediate_label(expr: object) -> str:
        return str(getattr(expr, "_intermediate_name", "") or "")

    @staticmethod
    def _expr_cache_key(expr: object) -> tuple | None:
        try:
            key = expr._structural_key()
            hash(key)
            return key
        except (AttributeError, NotImplementedError, TypeError, ValueError):
            return None


def _column_token(column: Any) -> str:
    if isinstance(column, DataColumn):
        return column.value
    return str(getattr(column, "value", column))


def _serialize_param_default(param: Any) -> str:
    value = getattr(param, "default_value", "")
    try:
        return str(param.get_value_alias(value))
    except (AttributeError, TypeError, ValueError):
        return _column_token(value)


def _visual_param_type(param: Any) -> str:
    alias = getattr(param, "alias", "") or ""
    if alias == "$F":
        return "FactorFreqParam"
    if alias == "$Rev":
        return "ReverseParam"
    return type(param).__name__


def _python_literal(value: Any) -> str:
    if isinstance(value, DataColumn):
        return repr(value.value)
    if isinstance(value, Enum):
        return repr(value.value)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return repr(value)
    return repr(str(value))
