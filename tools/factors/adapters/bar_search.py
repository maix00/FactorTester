"""TradeResearch source/scope adapter for Alpha-owned bar-search nodes."""

from __future__ import annotations

from typing import Any, Literal, cast

from alpha.factor import (
    BarSinceExpr as AlphaBarSinceExpr,
    DEFAULT_NAN_POLICY,
    MatchBarDistanceExpr as AlphaMatchBarDistanceExpr,
    NanPolicy,
)

from tools.factors.expr.core import FactorExpr
from tools.factors.expr.leaf import _to_expr
from tools.factors.adapters.lookback_scope import LookbackScope

Selection = Literal["nearest", "farthest"]


class ScopeLengthDefault(FactorExpr):
    """Source-independent marker for Alpha's dynamic scope-age default."""

    _alpha_dynamic_default = True

    def _structural_key(self) -> tuple[str]:
        return ("ScopeLengthDefault",)

    @property
    def op_name(self) -> str:
        return "scope_length"

    def _get_alias(self) -> str:
        return "SCOPE_LENGTH"


SCOPE_LENGTH = ScopeLengthDefault()


def _validate_select(select: str) -> Selection:
    if select not in {"nearest", "farthest"}:
        raise ValueError("bar search select must be 'nearest' or 'farthest'")
    return cast(Selection, select)


def _legacy_key(
    name: str,
    op: str,
    operands: tuple[FactorExpr, ...],
    *,
    scope: LookbackScope | None,
    lookback: FactorExpr | None,
    select: Selection,
    include_current: bool | None,
    nan_policy: NanPolicy,
) -> tuple[Any, ...]:
    identity = (
        name,
        op,
        tuple(operand._structural_key() for operand in operands),
        "partition-search:v2",
        None if scope is None else scope.structural_key(),
        None if lookback is None else lookback._structural_key(),
        select,
    )
    if include_current is not None:
        identity += (include_current,)
    return identity + (nan_policy.value,)


class BarSinceOp(FactorExpr, AlphaBarSinceExpr):
    """Host-context facade; Alpha owns search fields and node resolution."""

    _alpha_source_adapter = True

    def __init__(
        self,
        condition: FactorExpr,
        scope: LookbackScope | None = None,
        *,
        lookback: Any = None,
        select: str = "nearest",
        default: Any = SCOPE_LENGTH,
        include_current: bool = True,
        nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
    ) -> None:
        if scope is not None and not isinstance(scope, LookbackScope):
            raise TypeError(
                "bar_since scope must be created by "
                "scope_bars/scope_session/scope_trading_day"
            )
        AlphaBarSinceExpr.__init__(
            self,
            _to_expr(condition),
            scope,
            lookback=None if lookback is None else _to_expr(lookback),
            select=_validate_select(select),
            default=_to_expr(default),
            include_current=include_current,
            nan_policy=nan_policy,
        )
        self.op = "bar_since"
        self.operands = (self.condition, self.default)

    def resolve(self, *args: Any, **kwargs: Any) -> FactorExpr:
        return AlphaBarSinceExpr.resolve(self, *args, **kwargs)

    def _structural_key(self) -> tuple[Any, ...]:
        return _legacy_key(
            type(self).__name__, self.op, self.operands,
            scope=self.scope, lookback=self.lookback, select=self.select,
            include_current=self.include_current, nan_policy=self.nan_policy,
        )

    @property
    def op_name(self) -> str:
        return "BAR_SINCE"

    def _get_alias(self) -> str:
        return f"BAR_SINCE_{self.select.upper()}_{self.condition._get_alias()}"


class BarDistanceOp(FactorExpr, AlphaMatchBarDistanceExpr):
    """Host constructor for Alpha's CURRENT/CANDIDATE match node."""

    _alpha_source_adapter = True

    def __init__(
        self,
        value: FactorExpr,
        condition: FactorExpr,
        scope: LookbackScope | None = None,
        *,
        lookback: Any = None,
        select: str = "nearest",
        default: Any = SCOPE_LENGTH,
        include_current: bool = False,
        nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
    ) -> None:
        if scope is not None and not isinstance(scope, LookbackScope):
            raise TypeError(
                "bar_distance scope must be created by "
                "scope_bars/scope_session/scope_trading_day"
            )
        AlphaMatchBarDistanceExpr.__init__(
            self,
            _to_expr(value),
            _to_expr(condition),
            scope,
            lookback=None if lookback is None else _to_expr(lookback),
            select=_validate_select(select),
            default=_to_expr(default),
            include_current=include_current,
            nan_policy=nan_policy,
        )
        self.op = "bar_distance"
        self.operands = (self.value, self.condition, self.default)

    def resolve(self, *args: Any, **kwargs: Any) -> FactorExpr:
        return AlphaMatchBarDistanceExpr.resolve(self, *args, **kwargs)

    def _structural_key(self) -> tuple[Any, ...]:
        return _legacy_key(
            type(self).__name__, self.op, self.operands,
            scope=self.scope, lookback=self.lookback, select=self.select,
            include_current=None, nan_policy=self.nan_policy,
        )

    @property
    def op_name(self) -> str:
        return "BAR_DISTANCE"

    def _get_alias(self) -> str:
        return f"BAR_DISTANCE_{self.select.upper()}_{self.value._get_alias()}"


def bar_since(
    condition: Any,
    *,
    scope: LookbackScope | None = None,
    lookback: Any = None,
    select: str = "nearest",
    default: Any = SCOPE_LENGTH,
    include_current: bool = True,
    nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
) -> BarSinceOp:
    if scope is None and lookback is None:
        raise ValueError("bar search needs a partition scope or explicit lookback")
    return BarSinceOp(
        _to_expr(condition), scope, lookback=lookback, select=select,
        default=default, include_current=include_current,
        nan_policy=nan_policy,
    )


def bar_distance(
    value: Any,
    condition: Any,
    *,
    scope: LookbackScope | None = None,
    lookback: Any = None,
    select: str = "nearest",
    default: Any = SCOPE_LENGTH,
    nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
) -> BarDistanceOp:
    if scope is None and lookback is None:
        raise ValueError("bar search needs a partition scope or explicit lookback")
    return BarDistanceOp(
        _to_expr(value), _to_expr(condition), scope,
        lookback=lookback, select=select, default=default,
        nan_policy=nan_policy,
    )
