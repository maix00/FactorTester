# =============================================================================
# TradeResearch factor expression host adapter
# =============================================================================
from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, NamedTuple, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd
from alpha.factor import FactorExpr as AlphaFactorExpr
from alpha.factor.identity import semantic_structural_key
from alpha.factor.semantics import DEFAULT_NAN_POLICY, NanPolicy

from tools.data.types import DataFreq
from tools.decorators import factor_workspace

if TYPE_CHECKING:
    from tools.data.providers import DataProviderProductTS as DataSource
    from tools.factors.adapters.alpha.cross_sectional import CrossSectionalExprAdapter
    from tools.factors.adapters.alpha.rolling.builder import RollingBuilderAdapter
    from tools.factors.adapters.alpha.inputs.timeline import PanelTimeline
    from tools.parameters.Parameter import Parameter
    from tools.products.Product import Product


class EvaluateContext(NamedTuple):
    """TradeResearch inputs required to evaluate an Alpha expression graph."""

    products: Sequence["Product"]
    freq: DataFreq
    source: Optional["DataSource"] = None
    cache: Optional[Dict[Any, Any]] = None
    preloaded: Optional[Dict[Any, pd.DataFrame]] = None
    start_dt: Optional[Any] = None
    end_dt: Optional[Any] = None
    warmup_window: Optional[Any] = None
    run_result: Optional[Any] = None
    panel_timeline: Optional["PanelTimeline"] = None
    shared_cache_keys: Optional[frozenset[Tuple[Any, ...]]] = None
    execution_mode: str = "backtest"
    session_calendar: Any = None


_LAZY = None


def _lazy():
    """Import host adapters only when a graph operation needs one."""
    global _LAZY
    if _LAZY is None:
        from .refs import _to_expr, ConstExpr, ColumnRef, ParamRef
        from tools.factors.adapters.alpha.rolling.builder import RollingBuilderAdapter
        from tools.factors.adapters.alpha.shift import ShiftOp
        from tools.factors.adapters.alpha.cross_sectional import CrossSectionalExprAdapter
        _LAZY = {
            "_to_expr": _to_expr,
            "ConstExpr": ConstExpr,
            "ColumnRef": ColumnRef,
            "ParamRef": ParamRef,
            "RollingBuilderAdapter": RollingBuilderAdapter,
            "ShiftOp": ShiftOp,
            "CrossSectionalExprAdapter": CrossSectionalExprAdapter,
        }
    return _LAZY


@factor_workspace
class TradeResearchFactorExpr(AlphaFactorExpr):
    """TradeResearch host adapter over Alpha's canonical FactorExpr type."""

    def _make_operator(self, op: str, *operands: Any) -> "AlphaFactorExpr":
        """Bind Alpha's operator vocabulary to the host adapter node."""
        from tools.factors.adapters.alpha.composite import CompositeExprAdapter

        return CompositeExprAdapter(
            op, *(_lazy()["_to_expr"](operand) for operand in operands),
        )

    def compile_incremental(
        self,
        *,
        factor_alias: str = "factor",
        products: Sequence["Product"],
        source_freq: DataFreq | str | None = None,
        session_calendar: Any = None,
        execution_mode: str = "backtest",
    ) -> Any:
        """Compile into the run-scoped Alpha incremental executor."""
        from tools.factors.adapters.alpha.errors import UnsupportedStreamingFactor
        from tools.factors.adapters.alpha.execution.compiler import (
            compile_incremental_factor,
        )

        if not self.supports_incremental():
            raise UnsupportedStreamingFactor(
                f"{type(self).__name__} does not support incremental execution"
            )
        return compile_incremental_factor(
            factor_alias,
            self,
            tuple(products),
            source_freq=source_freq,
            session_calendar=session_calendar,
            execution_mode=execution_mode,
        )

    def evaluate(self, *, ctx: EvaluateContext) -> pd.DataFrame:
        """Evaluate a historical expression using an Alpha Rust plan."""
        execution_mode = getattr(ctx, "execution_mode", "backtest")
        if execution_mode not in {"backtest", "paper", "live"}:
            raise ValueError(f"unsupported factor execution mode: {execution_mode!r}")
        if execution_mode in {"paper", "live"}:
            raise RuntimeError(
                f"FactorExpr.evaluate is a historical batch API and cannot calculate "
                f"{execution_mode} signals; use the incremental Rust factor runtime"
            )

        cache = ctx.cache
        structural_key = self._structural_key()
        cacheable = (
            ctx.shared_cache_keys is not None
            and structural_key in ctx.shared_cache_keys
        )
        if cacheable and cache is not None and structural_key in cache:
            return cache[structural_key]

        from .refs import ColumnRef, ConstExpr, ParamRef
        from alpha.factor import MatchValueRef
        from tools.factors.adapters.alpha.planning.batch import (
            try_evaluate_alpha_batch_plan,
            unsupported_alpha_plan_nodes,
        )
        if isinstance(self, ParamRef):
            result = self.resolve().evaluate(ctx=ctx)
        elif isinstance(self, MatchValueRef):
            raise ValueError(
                f"{self.kind.upper()} is only valid inside FactorExpr.bar_distance condition"
            )
        else:
            planned = try_evaluate_alpha_batch_plan(self, ctx)
            if planned is not None:
                result = planned
            elif isinstance(self, ColumnRef):
                from tools.factors.adapters.alpha.inputs.columns import evaluate_column_input

                result = evaluate_column_input(self, ctx)
            elif isinstance(self, ConstExpr):
                # Constants are literal values, not an expression execution
                # fallback. Keep the leaf value at the host boundary; all
                # composed expressions must be accepted by Alpha's Rust plan.
                result = self.value
            else:
                blockers = unsupported_alpha_plan_nodes(self, ctx)
                details = ", ".join(blockers) if blockers else "planner returned no output"
                raise RuntimeError(
                    "factor expression has no Alpha Rust execution plan; " + details
                )

        if cacheable and cache is not None:
            cache[structural_key] = result
        from tools.factors.eval_progress import bump

        bump()
        return result

    def _presentation_fields(self):
        from .presentation import describe

        return describe(self)

    @factor_workspace
    def groupby_scope(self, scope: Any) -> "AlphaFactorExpr":
        """Aggregate within a trading-day, session, or bar-count partition."""
        from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeExprAdapter

        return GroupByScopeExprAdapter(scope, self)

    @factor_workspace
    def rolling(
        self,
        window: Union[int, str, pd.Timedelta, "AlphaFactorExpr", "Parameter"],
    ) -> "RollingBuilderAdapter":
        """Build a host-bound rolling expression with dynamic window support."""
        return _lazy()["RollingBuilderAdapter"](
            self, _lazy()["_to_expr"](window),
        )

    @factor_workspace
    def bar_distance(
        self,
        condition: Any,
        *,
        scope: Any = None,
        lookback: Any = None,
        select: str = "nearest",
        default: Any = None,
        include_current: bool = False,
        nan_policy: NanPolicy = DEFAULT_NAN_POLICY,
    ) -> "AlphaFactorExpr":
        """Distance to a matching historical value, scoped to this run."""
        from tools.factors.adapters.alpha.bar_search import SCOPE_LENGTH, bar_distance

        return bar_distance(
            self,
            condition,
            scope=scope,
            lookback=lookback,
            select=select,
            default=SCOPE_LENGTH if default is None else default,
            include_current=include_current,
            nan_policy=nan_policy,
        )

    @factor_workspace
    def shift(
        self,
        periods: Union[int, str, pd.Timedelta, "Parameter", "AlphaFactorExpr"] = 1,
    ) -> "AlphaFactorExpr":
        """Return an Alpha shift node with the TradeResearch period adapter."""
        period_expr = _lazy()["_to_expr"](periods)
        expression = AlphaFactorExpr.shift(self, period_expr)
        return _lazy()["ShiftOp"].from_alpha(expression)

    @factor_workspace
    def delta(
        self,
        period: Union[int, str, pd.Timedelta, "Parameter"] = 1,
    ) -> "AlphaFactorExpr":
        return self - self.shift(period)

    @factor_workspace
    def where(self, condition: Any, other: Any = np.nan) -> "AlphaFactorExpr":
        from tools.factors.adapters.alpha.conditional import where

        return where(condition, self, other)

    def _alpha_cross_section(self, method: str, *args, **kwargs):
        expression = getattr(AlphaFactorExpr, method)(self, *args, **kwargs)
        return _lazy()["CrossSectionalExprAdapter"].from_alpha(expression)

    @factor_workspace
    def cs_zscore(self):
        return self._alpha_cross_section("cs_zscore")

    @factor_workspace
    def cs_rank(self, mask: Any = None):
        return self._alpha_cross_section("cs_rank", mask=mask)

    @factor_workspace
    def cs_ordinal_rank(self, mask: Any = None, *, ascending: bool = True):
        return self._alpha_cross_section(
            "cs_ordinal_rank", mask=mask, ascending=ascending,
        )

    @factor_workspace
    def cs_group_rank(self, category: Any, mask: Any = None):
        return self._alpha_cross_section("cs_group_rank", category, mask=mask)

    @factor_workspace
    def cs_group_zscore(self, category: Any, mask: Any = None):
        return self._alpha_cross_section("cs_group_zscore", category, mask=mask)

    @factor_workspace
    def cs_group_demean(self, category: Any, mask: Any = None):
        return self._alpha_cross_section("cs_group_demean", category, mask=mask)

    @factor_workspace
    def cs_residualize(self, *exposures: "AlphaFactorExpr", mask: Any = None):
        return self._alpha_cross_section(
            "cs_residualize", *exposures, mask=mask,
        )

    @factor_workspace
    def cs_spearman(self, other: "AlphaFactorExpr"):
        return self._alpha_cross_section("cs_spearman", other)

    @factor_workspace
    def cs_corr(self, other: "AlphaFactorExpr"):
        return self._alpha_cross_section("cs_corr", other)
