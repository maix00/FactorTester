# =============================================================================
# tools/factors/expr/core.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

from alpha.factor.core import FactorExpr as AlphaFactorExpr
from alpha.factor import SYMMETRIC_FACTOR_OPS
from alpha.factor.identity import semantic_structural_key

import numpy as np
import pandas as pd
from typing import (
    TYPE_CHECKING, Any, Dict, Iterator, List, NamedTuple,
    Optional, Sequence, Set, Tuple, Union, cast
)

from tools.decorators import factor_workspace
from tools.data.types import DataFreq

if TYPE_CHECKING:
    from tools.products.Product import Product
    from tools.data.providers import DataProviderProductTS as DataSource
    from tools.parameters.Parameter import Parameter
    from .leaf import ConstExpr, ColumnRef
    from .rolling import RollingExpr
    from tools.factors.adapters.rolling import RollingExprAdapter
    from tools.factors.adapters.shift import ShiftOp
    from tools.factors.adapters.cross_sectional import CrossSectionalExprAdapter
    from .timeline import PanelTimeline


# ── 求值上下文（统一 evaluate/_evaluate 签名） ──
class EvaluateContext(NamedTuple):
    """因子表达式求值所需的所有上下文参数。

    Issue #2: 将 5 种 _evaluate() 签名变体统一为 ctx: EvaluateContext。
    Run window is explicit: factor evaluation callers must pass start_dt/end_dt.
    """
    products: Sequence['Product']
    freq: DataFreq
    source: Optional['DataSource'] = None
    cache: Optional[Dict[Any, Any]] = None
    preloaded: Optional[Dict[Any, pd.DataFrame]] = None
    start_dt: Optional[Any] = None  # DataTime | None
    end_dt: Optional[Any] = None  # DataTime | None
    warmup_window: Optional[Any] = None
    run_result: Optional[Any] = None
    panel_timeline: Optional['PanelTimeline'] = None
    shared_cache_keys: Optional[frozenset[Tuple[Any, ...]]] = None
    execution_mode: str = "backtest"



# ═════════════════════════════════════════════════════════════════════════════
# 延迟导入（避免与子模块的循环导入）
# ═════════════════════════════════════════════════════════════════════════════

_LAZY = None

def _lazy():
    global _LAZY
    if _LAZY is None:
        from .leaf import _to_expr, ConstExpr, ColumnRef, ParamRef
        from tools.factors.adapters.composite import CompositeExprAdapter
        from .rolling import RollingExpr
        from tools.factors.adapters.rolling import RollingExprAdapter
        from tools.factors.adapters.shift import ShiftOp
        from tools.factors.adapters.cross_sectional import CrossSectionalExprAdapter
        _LAZY = {
            '_to_expr': _to_expr,
            'ConstExpr': ConstExpr,
            'ColumnRef': ColumnRef,
            'ParamRef': ParamRef,
            'CompositeExprAdapter': CompositeExprAdapter,
            'RollingExpr': RollingExpr,
            'RollingExprAdapter': RollingExprAdapter,
            'ShiftOp': ShiftOp,
            'CrossSectionalExprAdapter': CrossSectionalExprAdapter,
        }
    return _LAZY


@factor_workspace
class FactorExpr(AlphaFactorExpr):
    """
    因子表达式抽象基类。

    所有叶子节点、算子节点、复合表达式都继承此类。
    核心能力：
      - 运算符重载（+, -, *, /, >, <, ==, &, |）
      - 依赖追踪（.dependencies 返回上游节点集合）
      - 求值接口（.evaluate(data, source=...) → DataFrame）
      - LaTeX 表达式生成（.to_latex() → str）

    数据源：
      evaluate() 接受 source: DataSource 参数。若未指定，自动为每个品种
      选择包含所需列的第一个可用数据源；若指定了 source，校验是否兼容后使用。
    """

    __array_priority__ = 1000

    # ── 中间因子标记 ──



    # ── 可哈希（用于 set/dict 中的依赖追踪和缓存） ──

    def __hash__(self) -> int:
        return id(self)

    # ── 结构等价（用于 FactorData 去重 key） ──

    _SYMMETRIC_OPS = SYMMETRIC_FACTOR_OPS

    def _structural_hash(self) -> int:
        """
        递归计算表达式树的结构 hash。

        对于对称二元运算，operand 顺序无关（先 sort operands 的 hash）。
        对于非对称运算，按原始顺序计算。
        """
        return hash(self._structural_key())

    def _structural_key(self) -> tuple:
        """
        返回表达式树的标准化元组表示，用于结构等价判断和 hash。

        格式：(type_tag, ...type_specific...)
        """
        raise NotImplementedError(
            f"{type(self).__name__} 未实现 _structural_key()")

    def _structural_eq(self, other: 'FactorExpr') -> bool:
        """基于结构的表达式等价判断。"""
        if type(self) is not type(other):
            return False
        return self._structural_key() == other._structural_key()

    # ── 子类必须实现的接口 ──

    def resolve(self, *args, **kwargs) -> 'FactorExpr':
        """将 ParamRef → 对应的 ConstExpr 或 ColumnRef（取决于参数值类型）。"""
        return self

    def supports_vectorized(self) -> bool:
        """Whether this expression can be evaluated as a whole historical table.

        Ordinary OHLCV-style FactorExpr graphs are vectorizable by default.
        Path-dependent or live-only nodes, such as future order-book/event
        fields, should override this to return False so backtest factor-mode
        selection can reject forced precomputation or choose live replay in
        auto mode.
        """
        return all(
            child.supports_vectorized()
            for child in getattr(self, "_operands", ())
            if isinstance(child, FactorExpr)
        )

    def supports_incremental(self) -> bool:
        """Whether this expression is intended to be incrementally compilable.

        Expressions default to being eligible for incremental compilation when
        their children are. This is intentionally independent from
        supports_vectorized(): live-only leaves can be non-vectorizable while
        still compiling into an incremental executor. The compiler remains the
        source of truth for detailed unsupported operators.
        """
        return all(
            child.supports_incremental()
            for child in getattr(self, "_operands", ())
            if isinstance(child, FactorExpr)
        )

    def compile_incremental(
        self,
        *,
        factor_alias: str = "factor",
        products: Sequence['Product'],
        source_freq: DataFreq | str | None = None,
        execution_mode: str = "backtest",
    ) -> Any:
        """Compile this FactorExpr into a run-scoped incremental executor."""
        from tools.factors.evaluation.incremental import (
            UnsupportedStreamingFactor,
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
            execution_mode=execution_mode,
        )

    def evaluate(self, *args, ctx: Optional['EvaluateContext'] = None, **kwargs) -> pd.DataFrame:
        """求值：对给定品种集合和数据频率，计算因子值。

        支持两种调用方式（Issue #2 迁移过渡期兼容）：
          - 新式: expr.evaluate(ctx=EvaluateContext(products, freq, ...))
          - 旧式: expr.evaluate(products, freq, source=..., cache=..., preloaded=...)
        """
        if ctx is None:
            ctx = EvaluateContext(
                products=cast('Sequence[Product]', args[0] if len(args) > 0 else kwargs.get('products')),
                freq=cast(DataFreq, args[1] if len(args) > 1 else kwargs.get('freq')),
                source=kwargs.get('source', None),
                cache=kwargs.get('cache', None),
                preloaded=kwargs.get('preloaded', None),
                start_dt=kwargs.get('start_dt', None),
                end_dt=kwargs.get('end_dt', None),
                warmup_window=kwargs.get('warmup_window', None),
                run_result=kwargs.get('run_result', None),
                panel_timeline=kwargs.get('panel_timeline', None),
                shared_cache_keys=kwargs.get('shared_cache_keys', None),
                execution_mode=kwargs.get('execution_mode', 'backtest'),
            )
        execution_mode = getattr(ctx, "execution_mode", "backtest")
        if execution_mode not in {"backtest", "paper", "live"}:
            raise ValueError(f"unsupported factor execution mode: {execution_mode!r}")
        if execution_mode in {"paper", "live"}:
            raise RuntimeError(
                f"FactorExpr.evaluate is a historical batch API and cannot calculate "
                f"{execution_mode} signals; use the incremental Rust factor runtime"
            )
        cache = ctx.cache
        sk = self._structural_key()
        cacheable = (
            ctx.shared_cache_keys is not None and sk in ctx.shared_cache_keys
        )
        if cacheable and cache is not None and sk in cache:
            return cache[sk]
        from .leaf import ColumnRef, ConstExpr, ParamRef
        from alpha.factor import MatchValueRef
        from tools.factors.evaluation.rust_batch_plan import try_evaluate_rust_plan, unsupported_plan_nodes

        # Parameters are bound before a numerical plan is built. Resolving a
        # default here is definition binding, not factor evaluation.
        if isinstance(self, ParamRef):
            result = self.resolve().evaluate(ctx=ctx)
        elif isinstance(self, MatchValueRef):
            raise ValueError(
                f"{self.kind.upper()} is only valid inside FactorExpr.bar_distance condition"
            )
        else:
            # Every non-leaf factor operation must execute in Alpha's Rust
            # plan. The former `_evaluate` fallback silently moved unsupported
            # expressions back to Python and made the execution engine depend
            # on which node happened to be at the graph root.
            planned = try_evaluate_rust_plan(self, ctx)
            if planned is not None:
                result = planned
            elif isinstance(self, (ColumnRef, ConstExpr)):
                # These are source/scalar inputs; they do not perform factor
                # math. All derived expressions must have a compiled plan.
                result = self._evaluate(ctx)
            else:
                blockers = unsupported_plan_nodes(self, ctx)
                details = ", ".join(blockers) if blockers else "planner returned no output"
                raise RuntimeError(
                    "factor expression has no Alpha Rust execution plan; " + details
                )
        if cacheable and cache is not None:
            cache[sk] = result
        # 全局求值进度：每次完成一个节点的实际计算后递增。
        # hook seam 归 engine 所有；server 只负责注册/消费，不反向渗入核心层。
        from tools.factors.eval_progress import bump as _bump
        _bump()
        return result
    
    def _evaluate(self, ctx: EvaluateContext) -> pd.DataFrame:
        """求值：对给定品种集合和数据频率，计算因子值。"""
        raise NotImplementedError

    @property
    def op_name(self) -> str:
        """表达式操作名，用于生成别名和 LaTeX。"""
        raise NotImplementedError




    def _presentation_fields(self):
        from .presentation import describe
        return describe(self)

    def _get_alias(self) -> str:
        """生成唯一别名，用于 Factor 注册。"""
        raise NotImplementedError

    def _repr_head(self) -> str:
        """单个节点的展示名（不含子节点）。"""
        if hasattr(self, 'op'):
            return str(getattr(self, 'op'))
        if hasattr(self, 'column'):
            col = getattr(self, 'column')
            return f"ColumnRef[{getattr(col, 'name', col)}]"
        if hasattr(self, 'param'):
            param = getattr(self, 'param')
            return f"ParamRef[{getattr(param, 'alias', param)}]"
        if hasattr(self, 'value'):
            return f"Const[{getattr(self, 'value')!r}]"
        return type(self).__name__

    def __repr__(self) -> str:
        operands = list(getattr(self, '_operands', ()))
        head = self._repr_head()
        if not operands:
            return head
        return f"{head}({', '.join(repr(op) for op in operands)})"

    def tree_repr(self, indent: int = 2, _level: int = 0) -> str:
        """以树状格式打印表达式。"""
        branch_indent = max(indent, 2)
        horizontal = '─' * (branch_indent - 1)
        lines = [(' ' * (indent * _level)) + self._repr_head()]

        def append_children(node: 'FactorExpr', prefix: str) -> None:
            operands = list(getattr(node, '_operands', ()))
            for index, operand in enumerate(operands):
                is_last = index == len(operands) - 1
                connector = ('└' if is_last else '├') + horizontal + ' '
                if isinstance(operand, FactorExpr):
                    lines.append(f"{prefix}{connector}{operand._repr_head()}")
                    extension = (' ' if is_last else '│') + (' ' * branch_indent)
                    append_children(operand, prefix + extension)
                else:
                    lines.append(f"{prefix}{connector}{operand!r}")

        append_children(self, '')
        return '\n'.join(lines)

    @property
    def is_leaf_ref(self) -> bool:
        """是否作为依赖追踪中的叶子引用节点。"""
        ops = getattr(self, '_operands', ())
        return len(list(ops)) == 0

    @property
    def dependencies(self) -> Set['FactorExpr']:
        """返回此节点依赖的叶子表达式集合（不含自身与 ConstExpr）。"""
        deps = {
            d for d in self.get_ref_types(FactorExpr, leaf_only=True)
            if not isinstance(d, _lazy()['ConstExpr'])
        }
        deps.discard(self)
        return deps

    @property
    def param_deps(self) -> Set['Parameter']:
        """返回此节点依赖的参数集合。"""
        from alpha.factor import ParamRef as AlphaParamRef

        params: dict[str, 'Parameter'] = {}
        seen: set[tuple] = set()
        stack = [self]
        while stack:
            node = stack.pop()
            key = node._structural_key()
            if key in seen:
                continue
            seen.add(key)
            if isinstance(node, AlphaParamRef):
                parameter = getattr(node, 'param', None)
                if parameter is None:
                    parameter = getattr(node, 'parameter', None)
                if parameter is not None:
                    params[parameter.alias] = parameter
            stack.extend(reversed(list(getattr(node, '_operands', ()))))
        return set(params.values())

    @property
    def ordered_param_deps(self) -> List['Parameter']:
        params = list(self.param_deps)
        params.sort(key=lambda p: (type(p).__name__, p.alias))
        return params
    
    def get_ref_types(self, typ: type, leaf_only: bool = False) -> Set[Any]:
        """收集表达式树中的所有指定类型的引用节点。"""
        result: Set[Any] = set()
        seen: set[tuple] = set()  # 用 structural_key 去重
        stack: list[FactorExpr] = [self]

        while stack:
            node = stack.pop()
            sk = node._structural_key()
            if sk in seen:
                continue
            seen.add(sk)
            ops = getattr(node, '_operands', [])
            ops_list = list(ops)
            # Alpha-owned expression nodes may participate in a TradeResearch
            # graph without inheriting this compatibility base. Treat their
            # explicit operand contract as the source of leaf-ness.
            is_leaf = getattr(node, 'is_leaf_ref', not ops_list)

            if isinstance(node, typ) and (not leaf_only or is_leaf):
                result.add(node)
            for op in reversed(ops_list):
                stack.append(op)

        return result

    @property
    def column_refs(self) -> Set['ColumnRef']:
        """收集表达式树中的所有 ColumnRef 叶子节点。"""
        return self.get_ref_types(_lazy()['ColumnRef'])

    @property
    def const_refs(self) -> Set['ConstExpr']:
        """收集表达式树中的所有 ConstExpr 叶子节点"""
        return self.get_ref_types(_lazy()['ConstExpr'])

    # ── 运算符重载：构建 Alpha 算子并绑定宿主上下文 ──

    @factor_workspace
    def __add__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('add', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __radd__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('add', _lazy()['_to_expr'](other), self)

    @factor_workspace
    def __sub__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('sub', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __rsub__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('sub', _lazy()['_to_expr'](other), self)

    @factor_workspace
    def __mul__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('mul', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __rmul__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('mul', _lazy()['_to_expr'](other), self)

    @factor_workspace
    def __truediv__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('div', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __rtruediv__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('div', _lazy()['_to_expr'](other), self)

    @factor_workspace
    def __neg__(self) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('neg', self)

    @factor_workspace
    def __pos__(self) -> 'FactorExpr':
        return self

    @factor_workspace
    def __abs__(self) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('abs', self)

    @factor_workspace
    def __gt__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('gt', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __lt__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('lt', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __ge__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('ge', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __le__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('le', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __eq__(self, other: Any) -> 'FactorExpr':  # type: ignore[override]
        return _lazy()['CompositeExprAdapter']('eq', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __ne__(self, other: Any) -> 'FactorExpr':  # type: ignore[override]
        return _lazy()['CompositeExprAdapter']('ne', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __and__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('and', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __or__(self, other: Any) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('or', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def __invert__(self) -> 'FactorExpr':
        return _lazy()['CompositeExprAdapter']('not', self)

    @factor_workspace
    def __pow__(self, other: Any) -> 'FactorExpr':
        """幂运算：self ** other。"""
        return _lazy()['CompositeExprAdapter']('pow', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def max(self, other: Any) -> 'FactorExpr':
        """逐元素最大值：max(self, other)。"""
        return _lazy()['CompositeExprAdapter']('bimax', self, _lazy()['_to_expr'](other))

    @factor_workspace
    def min(self, other: Any) -> 'FactorExpr':
        """逐元素最小值：min(self, other)。"""
        return _lazy()['CompositeExprAdapter']('bimin', self, _lazy()['_to_expr'](other))

    # ── 便利方法：时序算子 ──

    @factor_workspace
    def rolling_mean(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期移动平均（简单平均）。"""
        return _lazy()['RollingExprAdapter']('rolling_mean', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def groupby_scope(self, scope: Any) -> 'FactorExpr':
        """按作用域分区后聚合（当日／会话／每 K 根）。

        与 ``rolling`` 的固定长度滑动窗口不同：本方法在当前分区内累计，不跨分区
        回溯。例如 1 分钟频率下 ``X.rolling('1d')`` 是「最近 255 根」，而
        ``X.groupby_scope(scope_trading_day())`` 是「当日至当前根」。
        """
        from .groupby_scope import GroupByScopeExpr

        return GroupByScopeExpr(scope, self)

    def rolling(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExpr':
        """创建滚动窗口，支持 .truncate() + .mean()/.argmax_raw() 等逐步构建。

        示例：
            CLOSE.rolling(240).truncate(0, 8).argmin_raw()
        """
        return _lazy()['RollingExpr'](self, _lazy()['_to_expr'](window))

    @factor_workspace
    def rolling_std(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期移动标准差。"""
        return _lazy()['RollingExprAdapter']('rolling_std', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_var(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期移动方差。"""
        return _lazy()['RollingExprAdapter']('rolling_var', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_min(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期滚动最小值。"""
        return _lazy()['RollingExprAdapter']('rolling_min', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_max(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期滚动最大值。"""
        return _lazy()['RollingExprAdapter']('rolling_max', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_sum(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期滚动求和。"""
        return _lazy()['RollingExprAdapter']('rolling_sum', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_ema(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期指数移动平均（EMA, span=window）。"""
        return _lazy()['RollingExprAdapter']('rolling_ema', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_corr(self, other: 'FactorExpr', window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期滚动相关系数：self 与 other 的 rolling correlation。"""
        return _lazy()['RollingExprAdapter']('rolling_corr', _lazy()['_to_expr'](window), self, other)

    @factor_workspace
    def rolling_skew(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期滚动偏度。"""
        return _lazy()['RollingExprAdapter']('rolling_skew', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_median(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'RollingExprAdapter':
        """N 期滚动中位数。"""
        return _lazy()['RollingExprAdapter']('rolling_median', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_quantile(
        self,
        q: Any,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'RollingExprAdapter':
        """N 期滚动 q 分位数，q 必须位于 [0, 1]。"""
        if isinstance(q, (int, float)) and not 0.0 <= float(q) <= 1.0:
            raise ValueError("rolling quantile q must be between 0 and 1")
        return _lazy()['RollingExprAdapter'](
            'rolling_quantile', _lazy()['_to_expr'](window),
            self, _lazy()['_to_expr'](q),
        )

    @factor_workspace
    def rolling_mad(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'RollingExprAdapter':
        """N 期未缩放中位绝对偏差。"""
        return _lazy()['RollingExprAdapter']('rolling_mad', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_linreg_slope(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'RollingExprAdapter':
        """带截距的滚动线性时间趋势斜率。"""
        return _lazy()['RollingExprAdapter']('rolling_linreg_slope', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_linreg_r2(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'RollingExprAdapter':
        """带截距的滚动线性时间趋势 R²。"""
        return _lazy()['RollingExprAdapter']('rolling_linreg_r2', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_linreg_tstat(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'RollingExprAdapter':
        """滚动线性时间趋势斜率的 t 统计量。"""
        return _lazy()['RollingExprAdapter']('rolling_linreg_tstat', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_linreg_resid_std(
        self,
        window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter'],
    ) -> 'RollingExprAdapter':
        """滚动线性时间趋势回归的残差标准差。"""
        return _lazy()['RollingExprAdapter']('rolling_linreg_resid_std', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_argmax(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期内最大值出现位置（0=最早, 1=最新），归一化到 [0,1]。"""
        return _lazy()['RollingExprAdapter']('rolling_argmax', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def rolling_argmin(self, window: Union[int, str, pd.Timedelta, 'FactorExpr', 'Parameter']) -> 'RollingExprAdapter':
        """N 期内最小值出现位置（0=最早, 1=最新），归一化到 [0,1]。"""
        return _lazy()['RollingExprAdapter']('rolling_argmin', _lazy()['_to_expr'](window), self)

    @factor_workspace
    def bar_distance(
        self,
        condition: Any,
        *,
        scope: Any = None,
        lookback: Any = None,
        select: str = "nearest",
        default: Any = None,
    ) -> 'FactorExpr':
        """Distance to a matching historical value; unmatched defaults to scope age."""
        from tools.factors.adapters.bar_search import SCOPE_LENGTH, bar_distance

        return bar_distance(
            self,
            condition,
            scope=scope,lookback=lookback,
            select=select,
            default=SCOPE_LENGTH if default is None else default,
        )

    @factor_workspace
    def shift(self, periods: Union[int, str, pd.Timedelta, 'Parameter', 'FactorExpr'] = 1) -> 'ShiftOp':
        """前 N 期值：x.shift(1) 即昨天值。"""
        period_expr = _lazy()['_to_expr'](periods)
        expression = AlphaFactorExpr.shift(self, period_expr)
        return _lazy()['ShiftOp'].from_alpha(expression)

    @factor_workspace
    def delta(self, period: Union[int, str, pd.Timedelta, 'Parameter'] = 1) -> 'FactorExpr':
        """N 期变化量：self - self.shift(N)。"""
        return self - self.shift(period)

    @factor_workspace
    def log(self) -> 'FactorExpr':
        """自然对数。"""
        return _lazy()['CompositeExprAdapter']('log', self)

    @factor_workspace
    def sign(self) -> 'FactorExpr':
        """符号函数：+1, -1, 0。"""
        return _lazy()['CompositeExprAdapter']('sign', self)

    @factor_workspace
    def abs(self) -> 'FactorExpr':
        """绝对值。"""
        return _lazy()['CompositeExprAdapter']('abs', self)

    @factor_workspace
    def sqrt(self) -> 'FactorExpr':
        """平方根。"""
        return _lazy()['CompositeExprAdapter']('sqrt', self)

    @factor_workspace
    def tanh(self) -> 'FactorExpr':
        """逐元素双曲正切，将有限输入平滑压缩到 (-1, 1)。"""
        return _lazy()['CompositeExprAdapter']('tanh', self)

    @factor_workspace
    def where(self, condition: Any, other: Any = np.nan) -> 'FactorExpr':
        """按条件选择当前表达式，否则选择 ``other``。"""
        from tools.factors.adapters.conditional import where

        return where(condition, self, other)

    @factor_workspace
    def neg(self) -> 'FactorExpr':
        """取负。"""
        return _lazy()['CompositeExprAdapter']('neg', self)

    # Cross-sectional construction and semantics live in Alpha. The host
    # wrapper only supplies its evaluation context to the compiled Rust plan.
    def _alpha_cross_section(self, method: str, *args, **kwargs):
        from alpha.factor.core import FactorExpr as AlphaFactorExpr

        expression = getattr(AlphaFactorExpr, method)(self, *args, **kwargs)
        return _lazy()['CrossSectionalExprAdapter'].from_alpha(expression)

    @factor_workspace
    def cs_zscore(self):
        return self._alpha_cross_section('cs_zscore')

    @factor_workspace
    def cs_rank(self, mask: Any = None):
        return self._alpha_cross_section('cs_rank', mask=mask)

    @factor_workspace
    def cs_ordinal_rank(self, mask: Any = None, *, ascending: bool = True):
        return self._alpha_cross_section(
            'cs_ordinal_rank', mask=mask, ascending=ascending,
        )

    @factor_workspace
    def cs_group_rank(self, category: Any, mask: Any = None):
        return self._alpha_cross_section('cs_group_rank', category, mask=mask)

    @factor_workspace
    def cs_group_zscore(self, category: Any, mask: Any = None):
        return self._alpha_cross_section('cs_group_zscore', category, mask=mask)

    @factor_workspace
    def cs_group_demean(self, category: Any, mask: Any = None):
        return self._alpha_cross_section('cs_group_demean', category, mask=mask)

    @factor_workspace
    def cs_residualize(self, *exposures: 'FactorExpr', mask: Any = None):
        return self._alpha_cross_section(
            'cs_residualize', *exposures, mask=mask,
        )

    @factor_workspace
    def cs_spearman(self, other: 'FactorExpr'):
        return self._alpha_cross_section('cs_spearman', other)

    @factor_workspace
    def cs_corr(self, other: 'FactorExpr'):
        return self._alpha_cross_section('cs_corr', other)

# ═════════════════════════════════════════════════════════════════════════════
# Layer 1.5: 多元算子基类
# ═════════════════════════════════════════════════════════════════════════════
