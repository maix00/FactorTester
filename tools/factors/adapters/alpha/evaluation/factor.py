"""TradeResearch factor identity over Alpha expression graphs.

Alpha owns expression and operator semantics. This adapter binds resolved
factor identities to TradeResearch families, source metadata, and run results.
"""
from __future__ import annotations

import pandas as pd
from typing import TYPE_CHECKING, Any, Dict, Optional, Sequence, Set, Tuple

from tools.decorators import factor_workspace
from tools.data.types import DataFreq, UniqueNameObject
from tools.products.Product import Product
from alpha.factor import CompositeExpr as AlphaCompositeExpr, FactorExpr
from tools.factors.adapters.alpha.composite import CompositeExprAdapter
from tools.factors.adapters.alpha.signal_align import SignalAlign

if TYPE_CHECKING:
    from tools.factors.FactorFamily import FactorFamily
    from tools.factors.adapters.alpha.evaluation.session import FactorEvaluationSession

@factor_workspace
class Factor(UniqueNameObject, FactorExpr):
    """Bind a resolved Alpha expression to its TradeResearch factor identity.

    Historical calculation delegates to the Alpha Rust batch adapter. Live and
    paper signals use the incremental Alpha executor.
    """

    ref_prefix = "factor:v2:"

    @classmethod
    def from_frozen_identity(cls, value: object, *, resolver):
        from tools.factors.formula_identity import require_frozen_factor

        frozen = require_frozen_factor(value)
        hydrated = resolver(frozen)
        if not isinstance(hydrated, dict) or not isinstance(
            hydrated.get("expr"), FactorExpr,
        ):
            raise ValueError("Factor resolver must return an expression")
        return cls(
            hydrated["expr"],
            family=hydrated.get("family"),
            frozen_identity=frozen,
        )

    # 运行时动态属性（calc 后设置）
    name: str
    alias: str
    _expr: FactorExpr
    _func_expr: FactorExpr
    _source_expr: FactorExpr
    _freq: Optional[DataFreq] = None
    _source_freq: Optional[DataFreq] = None
    _source_data: Optional[pd.DataFrame] = None  # Unaligned result from the latest run.
    _data: Optional[pd.DataFrame] = None          # 信号对齐后的结果
    family: Optional[FactorFamily] = None

    def supports_incremental(self) -> bool:
        return self._source_expr.supports_incremental()

    def compile_incremental(
        self,
        *,
        factor_alias: str = "factor",
        products: Sequence[Product],
        source_freq: DataFreq | str | None = None,
        session_calendar: Any = None,
        execution_mode: str = "backtest",
    ) -> Any:
        return self._source_expr.compile_incremental(
            factor_alias=factor_alias,
            products=products,
            source_freq=source_freq or self._source_freq,
            session_calendar=session_calendar,
            execution_mode=execution_mode,
        )

    def clear(self):
        """清空所有计算结果。"""
        self._source_freq = None
        self._source_data = None
        self._data = None
        store=getattr(self,'_intermediate_results',None)
        if store is not None:
            store.clear()
        self._intermediate_results = None

    def _strip_outer_and_set_freq(self, expr: FactorExpr, preserve_neg: bool, set_freq: bool = False) -> FactorExpr:
        """剥离 $Rev 产生的 neg(SignalAlign(...)) 包装层（不处理因子定义的自然 neg）。

        因子定义的自然最外层 neg 已在 FactorFamily.__new__ 中被剥离，
        此处仅处理 get_factors() 中 is_reversed 产生的 neg(SignalAlign(...)) 包装。
        
        preserve_neg=True  → _func_expr：剥离 SignalAlign，保留 $Rev 的 neg 包裹
        preserve_neg=False → _source_expr：同时剥离 SignalAlign 和 $Rev 的 neg
        """
        if isinstance(expr, SignalAlign):
            if set_freq:
                self._freq = DataFreq(expr.signal_freq)
            return expr.operands[0]
        if (
            isinstance(expr, (CompositeExprAdapter, AlphaCompositeExpr))
            and expr.op == 'neg'
            and len(expr.operands) == 1
            and isinstance(expr.operands[0], SignalAlign)
        ):
            if set_freq:
                self._freq = DataFreq(expr.operands[0].signal_freq)
            return expr.operands[0].operands[0] if not preserve_neg else \
                CompositeExprAdapter('neg', expr.operands[0].operands[0])
        return expr

    @staticmethod
    def _get_user_prefix(family: Optional['FactorFamily'] = None) -> Optional[str]:
        """Return explicit owner context without parsing object names."""
        if family is not None:
            return str(getattr(family, 'owner_ref', '') or '') or None
        try:
            from tools.factors.runtime_context import _active_user_prefix
            return _active_user_prefix.get()
        except ImportError:
            pass
        return 'public'

    @factor_workspace
    def __new__(cls, expr: FactorExpr, alias: Optional[str] = None,
                family: Optional[FactorFamily] = None,
                factor_ref: Optional[str] = None,
                owner_ref: Optional[str] = None,
                frozen_identity: Optional[dict] = None,
                *args, **kwargs):
        if expr.param_deps:
            raise ValueError(f"Factor 表达式不能包含未解析的参数引用：{expr.param_deps}")
        if frozen_identity is not None:
            from tools.factors.formula_identity import require_frozen_factor
            frozen_identity = require_frozen_factor(frozen_identity)
            if factor_ref not in {None, "", frozen_identity["ref"]}:
                raise ValueError("factor_ref conflicts with frozen identity")
            factor_ref = frozen_identity["ref"]
            alias = frozen_identity["alias"]
            owner_ref = frozen_identity["owner_ref"]
        core_alias = alias or cls.__name__
        selected_owner = str(owner_ref or cls._get_user_prefix(family) or "public")
        if factor_ref:
            name = str(factor_ref)
        elif selected_owner:
            name = (
                f"runtime-factor:{selected_owner}:{core_alias}:"
                f"{expr.semantic_fingerprint()}"
            )
        else:
            name = f"runtime-factor:{core_alias}:{expr.semantic_fingerprint()}"
        name = kwargs.pop('name', name)
        alias = kwargs.pop('alias', core_alias)

        # 去重由 UniqueNameObject.__new__ 按 name 完成
        instance = UniqueNameObject.__new__(
            cls, name=name, alias=alias, frozen_identity=frozen_identity,
        )

        if not hasattr(instance, '_initialized'):
            instance._expr = expr
            instance._func_expr = instance._strip_outer_and_set_freq(expr, preserve_neg=True, set_freq=True)
            instance._source_expr = instance._strip_outer_and_set_freq(expr, preserve_neg=False)
            instance.family = family
            instance.factor_ref = str(factor_ref or "")
            instance.owner_ref = selected_owner
            instance._intermediate_results = None
            super(FactorExpr, instance).__init__()
        return instance
    
    # __eq__/__hash__ 继承自 UniqueNameObject（按 name 比较/哈希）。
    # 显式覆盖是为了阻断 FactorExpr.__eq__（返回表达式节点会破坏 dict key 协议）。
    # UniqueNameObject 已提供正确行为，无需额外 bridge。

    def _structural_key(self) -> tuple:
        """代理到内部已解析表达式树的结构键（IC 测试需要）。"""
        return self._expr._structural_key()

    def __getattr__(self, item):
        # 内部属性不可代理，避免 __new__ 中 hasattr() 调用触发的无限递归
        # __eq__/__hash__ 不可代理 — FactorExpr.__eq__ 返回表达式节点会破坏 dict key 协议
        if item in ('_expr', '_initialized', '_func_expr', '_source_expr', '_data',
                     '_source_data', '__eq__', '__hash__'):
            raise AttributeError(item)
        return getattr(self._expr, item)

    def evaluate(self, products: Sequence['Product']|set['Product'],
                 freq: Optional[DataFreq] = None, *args,
                 start_dt: Any = None, end_dt: Any = None,
                 warmup_window: Any = None, **kwargs) -> pd.DataFrame:
        """Evaluate this factor using Alpha's historical Rust batch plan."""
        from tools.factors.adapters.alpha.evaluation.batch import evaluate_factor_batch

        return evaluate_factor_batch(
            self, products, freq, *args, start_dt=start_dt, end_dt=end_dt,
            warmup_window=warmup_window, **kwargs,
        )

    
    def formulas(self):
        from alpha.factor.presentation import formula_bundle
        template=getattr(self.family,'_expr',self._expr)
        return formula_bundle(template,bound_expression=self._expr,final_name=str(self.alias))

    def to_latex(self, final_name='X', **kwargs):
        return self._expr.to_latex(final_name,**kwargs)

    def _collect_intermediates_from_cache(self, cache=None, *, requested=()):
        from alpha.factor.results import IntermediateIndex, IntermediateResults
        index=IntermediateIndex(self._expr) if requested else None
        results=IntermediateResults(index,requested) if index is not None else None
        if results is not None:
            results.replace(cache or {})
        session=self._get_active_evaluation_session()
        if session is not None:
            session._get_result(self).intermediate_results=results
        else:
            self._intermediate_results=results

    @factor_workspace
    def get_intermediate(self,key):
        """Look up an explicitly collected output; never compute on demand."""
        session=self._get_active_evaluation_session()
        result=(session.results.get(self) if session is not None else None)
        values=getattr(result,'intermediate_results',None) if session is not None else getattr(self,'_intermediate_results',None)
        return None if values is None else values.get(key)

    @property
    @factor_workspace
    def freq(self) -> DataFreq:
        if self._freq is not None:
            return self._freq
        t = self.table
        if t is None or t.empty:
            raise ValueError(f"{self}: 因子频率未能推断")
        idx = t.index
        if isinstance(idx, pd.MultiIndex):
            signal_name = next((n for n in idx.names if n and str(n).startswith('_SIGNAL')), None)
            if signal_name is not None:
                freq_str = str(signal_name).split('@', 1)[-1] if '@' in str(signal_name) else str(signal_name)
                try:
                    return DataFreq(freq_str)
                except Exception:
                    pass
        raise ValueError(f"{self}: 因子频率未能推断")
    
    @property
    @factor_workspace
    def source_table(self) -> pd.DataFrame:
        session = self._get_active_evaluation_session()
        if session is not None:
            r = session.results.get(self)
            if r is not None and hasattr(r, 'source_table') and not r.source_table.empty:
                return r.source_table
        if self._source_data is not None:
            return self._source_data
        return pd.DataFrame()

    @property
    @factor_workspace
    def table(self) -> pd.DataFrame:
        session = self._get_active_evaluation_session()
        if session is not None:
            r = session.results.get(self)
            if r is not None and not r.table.empty:
                return r.table
        if self._data is not None:
            return self._data
        return pd.DataFrame()

    @table.setter
    @factor_workspace
    def table(self, value: pd.DataFrame):
        self._data = value

    @property
    @factor_workspace
    def products(self) -> Set['Product']:
        """参与计算的 Product 集合，从 source_table 的列名提取。"""
        st = self.source_table
        if st.empty:
            return set()
        return {col for col in st.columns if isinstance(col, Product)}

    @property
    @factor_workspace
    def expr(self) -> 'FactorExpr':
        return self._expr

    @staticmethod
    def _get_active_evaluation_session() -> 'Optional[FactorEvaluationSession]':
        try:
            from tools.factors.runtime_context import _active_evaluation_session
            return _active_evaluation_session.get()
        except ImportError:
            return None
