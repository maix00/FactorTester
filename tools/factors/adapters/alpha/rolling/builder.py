"""Host-context builder for Alpha rolling operators.

TradeResearch owns duration-to-bar resolution and truncation context. Alpha
owns the rolling operator inventory and expression construction; this adapter
binds those nodes to the Rust bridge's source-aware window contract.
"""
from __future__ import annotations

from typing import Any, Optional, Sequence, Set

from alpha.factor import (
    DEFAULT_MIN_PERIODS,
    DEFAULT_NAN_POLICY,
    ROLLING_AGGREGATIONS,
    NanPolicy,
    RollingExpr as AlphaRollingExpr,
    RollingOp as AlphaRollingOp,
    RollingPairOp as AlphaRollingPairOp,
)
from alpha.factor.annotations import copy_annotation

from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr
from tools.factors.adapters.alpha.refs import ConstExpr, _to_expr
from tools.factors.adapters.alpha.rolling.op import HostRollingOp
from tools.factors.adapters.alpha.rolling.windows import WindowBarsExpr


class RollingBuilderAdapter(TradeResearchFactorExpr):
    """Bind a host window and truncation to Alpha's rolling expression API."""

    _alpha_alias_token = "rolling"

    def __init__(
        self,
        data: FactorExpr,
        window: FactorExpr,
        trunc_start: Optional[FactorExpr] = None,
        trunc_end: Optional[FactorExpr] = None,
        min_periods: int | FactorExpr | None = DEFAULT_MIN_PERIODS,
        nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
    ) -> None:
        self._data = data
        self._window = window
        self._trunc_start = trunc_start
        self._trunc_end = trunc_end
        self._min_periods = _to_expr(min_periods) if min_periods is not None else None
        self._nan_policy = nan_policy

    @property
    def _operands(self) -> Sequence[FactorExpr]:
        operands = [self._data, self._window]
        if self._trunc_start is not None:
            operands.append(self._trunc_start)
        if self._trunc_end is not None:
            operands.append(self._trunc_end)
        return tuple(operands)

    @property
    def is_leaf_ref(self) -> bool:
        return False

    @property
    def op_name(self) -> str:
        return "rolling"

    @property
    def bars(self) -> WindowBarsExpr:
        return WindowBarsExpr(self._window)

    def semantics(
        self,
        *,
        min_periods: int | None = DEFAULT_MIN_PERIODS,
        nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
    ) -> "RollingBuilderAdapter":
        return type(self)(
            self._data, self._window, self._trunc_start, self._trunc_end,
            min_periods, nan_policy,
        )

    def truncate(self, start: Any, end: Any) -> "RollingBuilderAdapter":
        return type(self)(
            self._data, self._window, _to_expr(start), _to_expr(end),
            self._min_periods, self._nan_policy,
        )

    def min(self) -> HostRollingOp:
        return self._make_rolling_op("min")

    def max(self) -> HostRollingOp:
        return self._make_rolling_op("max")

    def __getattr__(self, name: str):
        if name not in ROLLING_AGGREGATIONS:
            raise AttributeError(name)

        def aggregate(*args: Any, **kwargs: Any) -> HostRollingOp:
            if kwargs:
                raise TypeError(f"rolling {name} does not accept keyword arguments")
            return self._make_rolling_op(name, *args)

        return aggregate

    def _make_rolling_op(self, aggregation: str, *args: Any) -> HostRollingOp:
        if aggregation == "quantile":
            if len(args) != 1:
                raise TypeError("rolling quantile requires one q argument")
            q = args[0]
            if isinstance(q, (int, float)) and not 0.0 <= float(q) <= 1.0:
                raise ValueError("rolling quantile q must be between 0 and 1")
            alpha_args = (0.5,) if isinstance(q, FactorExpr) or hasattr(q, "alias") else (q,)
        elif aggregation in {"corr", "cov"}:
            if len(args) != 1:
                raise TypeError(f"rolling {aggregation} requires one other expression")
            q = None
            alpha_args = (_to_expr(args[0]),)
        else:
            if args:
                raise TypeError(f"rolling {aggregation} does not accept arguments")
            q = None
            alpha_args = ()

        alpha_window = self._alpha_window()
        alpha_expr = AlphaRollingExpr(self._data, alpha_window)
        alpha_node = getattr(alpha_expr, aggregation)(*alpha_args)
        if isinstance(alpha_node, AlphaRollingPairOp):
            node_data = (alpha_node.left, alpha_node.right)
            op = alpha_node.op
        elif isinstance(alpha_node, AlphaRollingOp):
            node_data = (alpha_node.data,)
            op = alpha_node.op.partition(":")[0]
        else:
            raise TypeError(f"Alpha returned an unsupported rolling node: {type(alpha_node).__name__}")

        if aggregation == "quantile":
            node_data += (_to_expr(q),)
        return HostRollingOp(
            f"rolling_{op}", self._window, *node_data,
            trunc_start=self._trunc_start,
            trunc_end=self._trunc_end,
            min_periods=self._min_periods,
            nan_policy=self._nan_policy,
        )

    def _alpha_window(self) -> int:
        """Give Alpha a valid representative window; the bridge resolves host windows."""
        value = self._window.value if isinstance(self._window, ConstExpr) else None
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            return 1
        return int(value)

    def _structural_key(self) -> tuple:
        base = ("RollingExpr", self._data._structural_key(), self._window._structural_key())
        if self._trunc_start is not None:
            base += (self._trunc_start._structural_key(),)
        if self._trunc_end is not None:
            base += (self._trunc_end._structural_key(),)
        min_periods = (
            self._min_periods._structural_key()
            if isinstance(self._min_periods, FactorExpr)
            else self._min_periods
        )
        return base + (min_periods, self._nan_policy.value)

    def resolve(self, *args: Any, **kwargs: Any) -> "RollingBuilderAdapter":
        data = self._data.resolve(*args, **kwargs)
        window = self._window.resolve(*args, **kwargs)
        trunc_start = self._trunc_start.resolve(*args, **kwargs) if self._trunc_start is not None else None
        trunc_end = self._trunc_end.resolve(*args, **kwargs) if self._trunc_end is not None else None
        min_periods = (
            self._min_periods.resolve(*args, **kwargs)
            if isinstance(self._min_periods, FactorExpr)
            else self._min_periods
        )
        return copy_annotation(
            self,
            type(self)(data, window, trunc_start, trunc_end, min_periods, self._nan_policy),
        )

    @property
    def dependencies(self) -> Set[FactorExpr]:
        dependencies = set(self._data.dependencies) | set(self._window.dependencies)
        if self._trunc_start is not None:
            dependencies.update(self._trunc_start.dependencies)
        if self._trunc_end is not None:
            dependencies.update(self._trunc_end.dependencies)
        if isinstance(self._min_periods, FactorExpr):
            dependencies.update(self._min_periods.dependencies)
        return dependencies

    def get_ref_types(self, typ: type, leaf_only: bool = False) -> Set[Any]:
        refs: Set[Any] = set()
        if isinstance(self._data, typ) and (not leaf_only or self._data.is_leaf_ref):
            refs.add(self._data)
        refs.update(self._data.get_ref_types(typ, leaf_only))
        refs.update(self._window.get_ref_types(typ, leaf_only))
        for trunc in (self._trunc_start, self._trunc_end):
            if trunc is not None:
                refs.update(trunc.get_ref_types(typ, leaf_only))
        if isinstance(self._min_periods, FactorExpr):
            refs.update(self._min_periods.get_ref_types(typ, leaf_only))
        return refs

__all__ = ["RollingBuilderAdapter"]
