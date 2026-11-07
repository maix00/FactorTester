# =============================================================================
# tools/factors/expr/leaf.py
# 因子表达式系统 — 从 FactorExpr.py 拆分
# =============================================================================
from __future__ import annotations

import json
import numpy as np
import pandas as pd
from functools import lru_cache
from collections.abc import Mapping
from typing import (
    TYPE_CHECKING, Any, Optional, Set
)

from tools.data.types import DataColumn, DataColumnRef, normalize_data_column
from tools.data.types import DataFreq

if TYPE_CHECKING:
    from tools.products.Product import Product
    from tools.data.providers import DataProviderProductTS as DataSource
    from tools.data.views.ProductDataView import ProductDataView
    from tools.parameters.Parameter import Parameter


from alpha.factor.annotations import copy_annotation
from alpha.factor.adjustment import ContinuousAdjustmentOperator
from alpha.factor import (
    FactorExpr as AlphaFactorExpr,
    ColumnRef as AlphaColumnRef,
    ConstExpr as AlphaConstExpr,
    ParamRef as AlphaParamRef,
)

from .core import FactorExpr, EvaluateContext
from .operands import OperandExpr


_REALTIME_EXECUTION_MODES = frozenset({"paper", "live"})
_PRECOMPUTED_NATIVE_ADJUSTED_COLUMNS = frozenset({
    DataColumn.OPEN_ADJUSTED,
    DataColumn.HIGH_ADJUSTED,
    DataColumn.LOW_ADJUSTED,
    DataColumn.CLOSE_ADJUSTED,
})
_NATIVE_ADJUSTED_RAW_COLUMNS = {
    DataColumn.OPEN_ADJUSTED: DataColumn.OPEN,
    DataColumn.HIGH_ADJUSTED: DataColumn.HIGH,
    DataColumn.LOW_ADJUSTED: DataColumn.LOW,
    DataColumn.CLOSE_ADJUSTED: DataColumn.CLOSE,
}


@lru_cache(maxsize=1)
def _native_adjustment_parameters():
    """The shared defaults behind native adjusted-column identities.

    Keeping one parameter set across OA/HA/LA/CA means a factor cannot silently
    use different roll rules for the four prices that make up one bar.
    """
    from tools.parameters import DataColumnParam, FactorParam, FinRangeParam

    return (
        FinRangeParam(
            "ContinuousAdjustmentDirection",
            value_space=["forward", "backward"],
            default_value="forward",
        ),
        FactorParam(
            "ContinuousAdjustmentNumerator",
            default_value=DataColumn.CLOSE,
        ),
        FactorParam(
            "ContinuousAdjustmentDenominator",
            default_value=DataColumn.CLOSE,
        ),
        DataColumnParam("BundleAdjustedDataColumn", default_value=None),
        FinRangeParam(
            "ReuseBundleAdjustedData",
            value_space=[False, True],
            default_value=False,
        ),
    )


def _default_adjustment_policy() -> dict[str, Any]:
    from traderesearch_data.nautilus import ContinuousAdjustmentPolicy

    return ContinuousAdjustmentPolicy.default().manifest()


def _policy_for_adjustment_inputs(
    policy: Mapping[str, Any],
    roles: tuple[str, ...],
    operands: tuple[FactorExpr, ...],
) -> dict[str, Any]:
    """Freeze the selected adjustment direction and ratio-price expressions."""
    if not roles:
        return dict(policy)
    by_role = dict(zip(roles, operands[1:]))
    reuse_source_data = by_role.get("reuse_source_data")
    if isinstance(reuse_source_data, ConstExpr):
        if type(reuse_source_data.value) is not bool:
            raise ValueError("ReuseBundleAdjustedData must resolve to a boolean")
        reuse_source_data = reuse_source_data.value
    return ContinuousAdjustmentOperator.from_factor_inputs(
        policy,
        direction=by_role.get("direction"),
        ratio_numerator=by_role.get("ratio_numerator"),
        ratio_denominator=by_role.get("ratio_denominator"),
        reuse_source_data=reuse_source_data,
    ).manifest()


def _ratio_input_expression(param: Any, param_values: Mapping[str, Any] | None) -> FactorExpr | None:
    """Peek at a selected ratio input before recursively resolving it."""
    from tools.parameters import DataColumnParam

    value = (
        param_values[param.alias]
        if param_values is not None and param.alias in param_values
        else param.default_value
    )
    if isinstance(value, FactorExpr):
        return value
    if isinstance(param, DataColumnParam):
        try:
            return ColumnRef(normalize_data_column(value))
        except (TypeError, ValueError):
            return None
    try:
        from tools.factors.factor_param_resolution import resolve_factor_param_expr

        expression, _factor = resolve_factor_param_expr(value)
        return expression if isinstance(expression, FactorExpr) else None
    except (TypeError, ValueError, RuntimeError):
        return None


def _contains_native_adjusted_column(expression: FactorExpr | None) -> bool:
    if expression is None:
        return False
    return any(
        isinstance(node, ColumnRef)
        and isinstance(node.column, DataColumn)
        and node.column in _NATIVE_ADJUSTED_RAW_COLUMNS
        for node in expression.get_ref_types(ColumnRef)
    )


def _validate_column_execution_mode(
    column: DataColumn | DataColumnRef,
    ctx: EvaluateContext,
) -> None:
    mode = getattr(ctx, "execution_mode", "backtest")
    if mode not in {"backtest", "paper", "live"}:
        raise ValueError(f"unsupported factor execution mode: {mode!r}")
    if mode not in _REALTIME_EXECUTION_MODES:
        return

    if isinstance(column, DataColumnRef):
        adjustment = dict(column.adjustment)
        raw = (
            adjustment.get("state") == "raw"
            and adjustment.get("method") in {None, "none"}
            and adjustment.get("direction") in {None, "none"}
            and adjustment.get("price_basis") in {None, "raw_close"}
            and adjustment.get("anchor") in {None, "none"}
        )
        if not raw:
            raise ValueError(
                f"precomputed or unspecified Bundle adjustment column "
                f"{column.bundle_id}/{column.member_id}/{column.column_key} "
                f"cannot be used for {mode} factor calculation; provide a raw "
                "column and apply adjustment in the real-time Rust plan"
            )
        return

    if column in _PRECOMPUTED_NATIVE_ADJUSTED_COLUMNS:
        raise ValueError(
            f"precomputed adjusted column {column.name} cannot be used for {mode} "
            "factor calculation; provide a raw column and apply adjustment in the "
            "real-time Rust plan"
        )





class ColumnRef(FactorExpr, AlphaColumnRef):
    """
    数据列身份。原生复权 OHLC 列会在 resolve 时展开为带默认参数的复合因子。

    示例：
        close = ColumnRef(DataColumn.CLOSE_ADJUSTED)
        high  = ColumnRef(DataColumn.HIGH_ADJUSTED)
        vol   = ColumnRef(DataColumn.VOLUME)

    原始列和 Bundle 列在运行时读取；复权枚举在运行时必须先展开为复权算子。
    """

    def __init__(self, column: DataColumn | DataColumnRef | str | dict):
        self.column = normalize_data_column(column)
        AlphaColumnRef.__init__(self, self.column)
        self._adjustment_raw_ref = None
        self._adjustment_param_refs = None

    @property
    def _operands(self) -> tuple[FactorExpr, ...]:
        if self.column not in _NATIVE_ADJUSTED_RAW_COLUMNS:
            return ()
        if self._adjustment_raw_ref is None:
            self._adjustment_raw_ref = ColumnRef(
                _NATIVE_ADJUSTED_RAW_COLUMNS[self.column],
            )
        if self._adjustment_param_refs is None:
            self._adjustment_param_refs = tuple(
                ParamRef(param) for param in _native_adjustment_parameters()
            )
        return (self._adjustment_raw_ref, *self._adjustment_param_refs)

    @property
    def is_leaf_ref(self) -> bool:
        return self.column not in _NATIVE_ADJUSTED_RAW_COLUMNS

    @property
    def required_columns(self) -> Set[str]:
        """此列引用所需的数据列名（用于校验数据源是否兼容）。"""
        if isinstance(self.column, DataColumnRef):
            return {
                self.column.column_key,
                self.column.name,
                self.column.factor_name_token,
            }
        if self.column in _NATIVE_ADJUSTED_RAW_COLUMNS:
            raw_column = _NATIVE_ADJUSTED_RAW_COLUMNS[self.column]
            return {raw_column.name, raw_column.value, DataColumn.CLOSE.name, DataColumn.CLOSE.value}
        return {self.column.name, self.column.value}

    def resolve(self, param_values: dict | None = None, *args, **kwargs) -> FactorExpr:
        if self.column not in _NATIVE_ADJUSTED_RAW_COLUMNS:
            return self
        _raw, direction, numerator, denominator, bundle_adjusted_data, reuse_source_data = self._operands
        expression = ColumnAdjustmentExpr(
            ColumnRef(_NATIVE_ADJUSTED_RAW_COLUMNS[self.column]),
            _default_adjustment_policy(),
            direction=direction,
            ratio_numerator=numerator,
            ratio_denominator=denominator,
            bundle_adjusted_data=bundle_adjusted_data,
            reuse_source_data=reuse_source_data,
        )
        return copy_annotation(
            self, expression.resolve(param_values=param_values, *args, **kwargs),
        )

    def _select_source(self, product: 'Product', freq: DataFreq,
                       source: Optional['DataSource'] = None) -> Optional['DataSource']:
        """
        为给定品种选择数据源。返回 None 表示无需指定（ProductDataView 使用自己的加载逻辑）。

        - 若 source 已指定：校验该品种在此 source+freq 下是否有数据
        - 若未指定：遍历 DataSource 找到第一个可用且包含所需列的源
        - 若无注册的数据源：返回 None，由 ProductDataView 自行加载
        """
        from tools.data.providers import DataProviderProductTS as DataSource

        return DataSource.select_for_product(product, freq, source)

    def _evaluate(self, ctx: EvaluateContext) -> pd.DataFrame:
        _validate_column_execution_mode(self.column, ctx)

        if self.column in _NATIVE_ADJUSTED_RAW_COLUMNS:
            raise RuntimeError(
                f"native adjusted DataColumn {self.column.value} is a factor identity; "
                "resolve it to its adjustment operator before execution"
            )

        if isinstance(self.column, DataColumnRef):
            source = getattr(ctx, "source", None)
            resolver = getattr(source, "resolve_data_column_ref", None)
            if not callable(resolver):
                raise ValueError(
                    "source-bound Bundle DataColumnRef requires a capability-backed "
                    "resolve_data_column_ref adapter for "
                    f"{self.column.installation_ref}/{self.column.member_id}/"
                    f"{self.column.column_key} on node {self.column.node_id}"
                )
            result = resolver(self.column, context=ctx)
            if not isinstance(result, pd.DataFrame):
                raise TypeError("Bundle data column adapter must return a DataFrame")
            missing = set(ctx.products) - set(result.columns)
            if missing:
                raise ValueError(
                    "Bundle data column adapter omitted requested products: "
                    + ", ".join(map(str, sorted(missing, key=str)))
                )
            return result.reindex(columns=list(ctx.products))

        from tools.data.views.ProductDataView import ProductDataView

        products = ctx.products
        freq = ctx.freq
        source = ctx.source
        preloaded = ctx.preloaded
        column_name = self.column.name

        series_dict = {}
        for p in products:
            # 优先使用预加载数据
            if preloaded is not None:
                preload_key = (p, freq.name)
                preloaded_df = preloaded.get(preload_key)
                if preloaded_df is not None and column_name in preloaded_df.columns:
                    series_dict[p] = preloaded_df[column_name]
                    continue
                if preloaded_df is not None:
                    from tools.data.views.ProductDataView import ProductDataView
                    raw_col = ProductDataView._get_nonadjusted_col_name(column_name)
                    if ProductDataView._check_is_adjusted(column_name) and raw_col in preloaded_df.columns:
                        series_dict[p] = preloaded_df[raw_col]
                        continue

            dm: ProductDataView = getattr(p, freq.name)
            if source is not None:
                try:
                    dm.set_current_source(source)
                except ValueError as e:
                    raise Warning(f"ColumnRef: source {source.key} is not compatible with product {p.name} at freq {freq.name}") from e
            if dm.next_available_source() is None:
                continue  # 无可用数据源，跳过此品种
            col_name = column_name   # native raw column, e.g. 'CLOSE'

            # Native adjusted enum identities have already failed closed above;
            # this path only loads raw native columns.
            data = dm.get_and_adjust_cols(
                [col_name],
                copy=False,
                start_dt=ctx.start_dt,
                end_dt=ctx.end_dt,
                warmup_window=ctx.warmup_window,
            )
            if data.empty:
                continue
            series_dict[p] = data[col_name]

        result = pd.concat(series_dict, axis=1).sort_index(level=-1, sort_remaining=False)
        result.columns = list(series_dict.keys())
        run_result = ctx.run_result
        if (
            run_result is not None
            and isinstance(run_result.data_present_mask, pd.DataFrame)
            and run_result.data_present_mask.empty
        ):
            data_present_mask = pd.DataFrame(
                {
                    product: np.asarray(result.index.isin(series.index), dtype=bool)
                    for product, series in series_dict.items()
                },
                index=result.index,
                dtype=bool,
            )
            run_result.data_present_mask = data_present_mask
            run_result.data_present_all = bool(data_present_mask.to_numpy(dtype=bool).all())
        return result

    @property
    def op_name(self) -> str:
        return self.column.value


    def _get_alias(self) -> str:
        return self.column.value

    def _structural_key(self) -> tuple:
        column = (
            json.dumps(
                self.column.manifest(), sort_keys=True,
                separators=(",", ":"), ensure_ascii=False,
            )
            if isinstance(self.column, DataColumnRef)
            else self.column
        )
        adjustment_inputs = tuple(operand._structural_key() for operand in self._operands)
        key = ('ColumnRef', column)
        return key + (('native_adjustment_inputs', adjustment_inputs),) if adjustment_inputs else key


class ColumnAdjustmentExpr(OperandExpr):
    """Nested, source-owned adjustment of a column or FactorExpr input."""

    _INPUT_ROLES = (
        "direction", "ratio_numerator", "ratio_denominator",
        "bundle_adjusted_data", "reuse_source_data",
    )

    def __init__(
        self,
        operand: FactorExpr,
        policy: Mapping[str, Any] | Any,
        *,
        direction: FactorExpr | None = None,
        ratio_numerator: FactorExpr | None = None,
        ratio_denominator: FactorExpr | None = None,
        bundle_adjusted_data: FactorExpr | DataColumn | DataColumnRef | str | dict | None = None,
        reuse_source_data: FactorExpr | None = None,
    ):
        if not isinstance(operand, FactorExpr):
            raise TypeError("column adjustment requires a FactorExpr input")
        manifest = policy.manifest() if callable(getattr(policy, "manifest", None)) else policy
        if not isinstance(manifest, Mapping) or not manifest:
            raise ValueError("column adjustment policy must be a non-empty object")
        manifest = dict(manifest)
        if type(reuse_source_data) is bool:
            manifest["reuse_source_data"] = reuse_source_data
            reuse_source_data = None
        if bundle_adjusted_data is not None and not isinstance(bundle_adjusted_data, FactorExpr):
            bundle_adjusted_data = ColumnRef(bundle_adjusted_data)
        if isinstance(bundle_adjusted_data, ConstExpr) and bundle_adjusted_data.value is None:
            bundle_adjusted_data = None
        self.operator = ContinuousAdjustmentOperator.from_value(manifest)
        frozen_policy = tuple(sorted(
            (
                str(key),
                value if key == "reuse_source_data" else
                None if value is None else str(value),
            )
            for key, value in self.operator.manifest().items()
        ))
        if any(not key for key, _value in frozen_policy):
            raise ValueError("column adjustment policy keys must be non-empty")
        ratio_inputs = (direction, ratio_numerator, ratio_denominator)
        has_ratio_inputs = any(value is not None for value in ratio_inputs)
        if has_ratio_inputs and not all(isinstance(value, FactorExpr) for value in ratio_inputs):
            raise TypeError(
                "direction, ratio_numerator and ratio_denominator must be supplied "
                "together as FactorExpr inputs"
            )
        if has_ratio_inputs and reuse_source_data is None:
            reuse_source_data = ConstExpr(self.operator.reuse_source_data)
        if reuse_source_data is not None and not isinstance(reuse_source_data, FactorExpr):
            raise TypeError("reuse_source_data must be a boolean or FactorExpr")
        self.policy = frozen_policy
        role_values = {
            "direction": direction,
            "ratio_numerator": ratio_numerator,
            "ratio_denominator": ratio_denominator,
            "bundle_adjusted_data": bundle_adjusted_data,
            "reuse_source_data": reuse_source_data,
        }
        self.input_roles = tuple(
            role for role in self._INPUT_ROLES if role_values[role] is not None
        )
        super().__init__(
            "adjust_column", operand,
            *(role_values[role] for role in self.input_roles),
        )

    def _structural_extra(self) -> tuple:
        return (self.policy, self.input_roles)

    def resolve(self, *args, **kwargs) -> FactorExpr:
        param_values = kwargs.get("param_values")
        if self.input_roles:
            for role, child in zip(self.input_roles, self.operands[1:]):
                if role not in {"ratio_numerator", "ratio_denominator"}:
                    continue
                selected = (
                    _ratio_input_expression(child.param, param_values)
                    if isinstance(child, ParamRef) else child
                )
                if _contains_native_adjusted_column(selected):
                    raise ValueError(
                        "a native adjusted DataColumn cannot be its own adjustment "
                        "ratio input; choose a raw column or a source-bound series"
                    )
        resolved_operands = tuple(
            operand.resolve(*args, **kwargs) for operand in self.operands
        )
        policy = _policy_for_adjustment_inputs(
            dict(self.policy), self.input_roles, resolved_operands,
        )
        options = dict(zip(self.input_roles, resolved_operands[1:]))
        resolved = type(self)(resolved_operands[0], policy, **options)
        return copy_annotation(self, resolved)

    def _evaluate(self, ctx: EvaluateContext) -> pd.DataFrame:
        raise ValueError(
            "nested column adjustment requires a Rust factor-plan operator; "
            "Python source adapters must not calculate or materialize it"
        )

    @property
    def op_name(self) -> str:
        return "ADJUST_COLUMN"

    def _to_latex(self, subst=None) -> str:
        """Keep the adjustment semantics visible in frozen factor formulas."""
        from alpha.factor.latex_formatters import escape_text

        policy = dict(self.policy)
        label_keys = ("method", "direction", "price_basis", "anchor")
        policy_label = ",".join(
            f"{key}={policy[key]}" for key in label_keys if policy.get(key) is not None
        )
        if self.input_roles:
            policy_label += "; " + ", ".join(
                f"{role}={self.operands[index + 1]._to_latex(subst)}"
                for index, role in enumerate(self.input_roles)
            )
        operand = self.operands[0]._to_latex(subst)
        label = escape_text(policy_label)
        return (
            f"\\operatorname{{Adjust}}_{{\\text{{{label}}}}}"
            f"\\left({operand}\\right)"
        )

    def _get_alias(self) -> str:
        operand = self.operands[0]._get_alias()
        policy = dict(self.policy)
        signature = "_".join(
            str(policy[key]) for key in ("method", "direction", "price_basis")
            if policy.get(key)
        ) or "policy"
        alias = f"ADJ_{signature}_{operand}"
        if self.input_roles:
            alias += "_" + self.semantic_fingerprint()[:12]
        return alias


def adjust_column(
    value: FactorExpr | DataColumn | DataColumnRef | str | dict,
    policy: Mapping[str, Any] | Any,
    *,
    direction: FactorExpr | None = None,
    ratio_numerator: FactorExpr | None = None,
    ratio_denominator: FactorExpr | None = None,
    bundle_adjusted_data: FactorExpr | DataColumn | DataColumnRef | str | dict | None = None,
    reuse_source_data: FactorExpr | bool | None = None,
) -> ColumnAdjustmentExpr:
    """Build a nested adjustment expression without flattening its source ref."""
    expression = value if isinstance(value, FactorExpr) else ColumnRef(value)
    return ColumnAdjustmentExpr(
        expression,
        policy,
        direction=direction,
        ratio_numerator=ratio_numerator,
        ratio_denominator=ratio_denominator,
        bundle_adjusted_data=bundle_adjusted_data,
        reuse_source_data=reuse_source_data,
    )


class CategoryBoolRef(FactorExpr):
    """A category membership selection evaluated as a boolean product panel."""

    def __init__(self, category: Any, category_name: str):
        from tools.products.categories.Category import Category

        if not isinstance(category, Category):
            raise TypeError("CategoryBoolRef requires a Category")
        if category_name not in category.categories:
            raise ValueError(
                f"Category name {category_name!r} is not in {category.alias!r}"
            )
        self.category = category
        self.category_name = category_name

    @property
    def is_leaf_ref(self) -> bool:
        return True

    def evaluate(self, *args: Any, **kwargs: Any) -> pd.DataFrame:
        """Return the Rust-planned membership panel with its public bool dtype."""
        return super().evaluate(*args, **kwargs).astype(bool)

    @property
    def op_name(self) -> str:
        return f"CAT[{self.category.alias}:{self.category_name}]"


    def _get_alias(self) -> str:
        raw = f"CAT_{self.category.alias}_{self.category_name}"
        return ''.join(char if char.isalnum() or char == '_' else '_' for char in raw)

    def _structural_key(self) -> tuple:
        return (
            'CategoryBoolRef',
            self.category.alias,
            getattr(self.category, '_definition_key', None),
            self.category_name,
        )

class ParamRef(FactorExpr, AlphaParamRef):
    """
    参数引用 — 表达式树的叶子节点，运行时从 FactorFamily 注册表取参数值。

    示例：
        window_param = WindowParam('W', 5)            # 2. WindowParam 来自 tools/parameters
        close_ma = ColumnRef(DataColumn.CLOSE_ADJUSTED).rolling_mean(window_param)

        # 等价于：close_ma = CLOSE.rolling_mean(5)，但窗口长度由外部参数化

    支持的类型：
      - DataColumnParam: 值会被 rectify 为 DataColumn 后用于列查找
      - WindowParam: 值作为窗口参数传入 Alpha rolling 节点
      - 任意 Parameter: 值直接作为标量参与表达式计算
    """

    def __init__(self, param: 'Parameter'):
        AlphaParamRef.__init__(self, param)
        self.param = param
        self._nested_param_refs = None

    @property
    def _operands(self) -> tuple[FactorExpr, ...]:
        if self._nested_param_refs is None:
            from tools.parameters import DataColumnParam

            nested_params = ()
            if isinstance(self.param, DataColumnParam):
                default = self.param.default_value
                if isinstance(default, DataColumn) and default in _NATIVE_ADJUSTED_RAW_COLUMNS:
                    nested_params = _native_adjustment_parameters()
                elif isinstance(default, FactorExpr):
                    nested_params = tuple(default.ordered_param_deps)
            self._nested_param_refs = tuple(ParamRef(item) for item in nested_params)
        return self._nested_param_refs

    @property
    def is_leaf_ref(self) -> bool:
        return True

    def _evaluate(self, ctx: EvaluateContext) -> pd.DataFrame:
        raise RuntimeError("ParamRef._evaluate() 不得调用; 请先调用 resolve(param_values) 将 ParamRef 转为 ConstExpr/ColumnRef 后再求值")

    def resolve(self, param_values: dict | None = None, *args, **kwargs) -> FactorExpr:
        """从宿主对象的注册表中取出当前参数值。若提供 param_values 则优先从中查找。"""
        from tools.parameters import DataColumnParam, FactorParam
        factor = None

        if param_values is not None and self.param.alias in param_values:
            value = param_values[self.param.alias]
        else:
            value = self.param.default_value
        if isinstance(self.param, DataColumnParam):
            if value is None:
                resolved = ConstExpr(None)
            elif isinstance(value, FactorExpr):
                resolved = value.resolve(param_values=param_values, *args, **kwargs)
            else:
                resolved = ColumnRef(normalize_data_column(value)).resolve(
                    param_values=param_values, *args, **kwargs,
                )
        elif isinstance(self.param, FactorParam):
            from tools.factors.factor_param_resolution import resolve_factor_param_expr
            value, factor = resolve_factor_param_expr(value)
            if value is None:
                resolved = ConstExpr(None)
            else:
                resolved = value
                if not isinstance(resolved, FactorExpr):
                    raise TypeError(f"参数 {self.param.alias} 需要 FactorExpr，收到 {type(value).__name__}")
                resolved = resolved.resolve(param_values=param_values, *args, **kwargs)
                if factor is not None:
                    from alpha.factor.annotations import scoped_annotations
                    family=getattr(factor,'family',None)
                    label=f'{self.param.alias}.{getattr(family,"alias",self.param.alias)}'
                    resolved=scoped_annotations(resolved,label)
        else:
            resolved = ConstExpr(value)

        return copy_annotation(self,resolved)

    @property
    def op_name(self) -> str:
        return f"${{{self.param.alias}}}"



    def _get_alias(self) -> str:
        return f"P{self.param.alias}"

    def _structural_key(self) -> tuple:
        nested = tuple(item._structural_key() for item in self._operands)
        key = ('ParamRef', self.param.alias)
        return key + (('nested_param_inputs', nested),) if nested else key

class ConstExpr(FactorExpr, AlphaConstExpr):
    """
    常量表达式 — 标量、固定值或窗口/位移参数的叶子节点。

    当 value 是 int/float/ndarray 时 → 参与表达式运算，evaluate() 返回 self
    （由 CompositeExpr._apply_op 提取 .value 后内联处理）。

    当 value 是 pd.Timedelta/DataFreq 时 → 窗口/位移参数，
    evaluate() 直接返回 bar 数（int）。
    """

    def __init__(self, value: Any):
        self.value = value

    @property
    def _alpha_constant_value(self) -> Any:
        """Expose literals to Alpha simplification without importing this adapter."""
        return self.value

    def _alpha_constant_factory(self, value: Any) -> "ConstExpr":
        return type(self)(value)

    @property
    def is_leaf_ref(self) -> bool:
        return True

    def _evaluate(self, ctx: EvaluateContext) -> Any:
        return self.value

    @property
    def op_name(self) -> str:
        return f"const({self.value})"


    def _get_alias(self) -> str:
        v = self.value
        if isinstance(v, (int, float)):
            return str(v).replace('.', 'd').replace('-', 'N')
        return 'const'

    def _structural_key(self) -> tuple:
        v = self.value
        if isinstance(v, np.ndarray):
            return ('ConstExpr', 'ndarray', str(v.dtype), tuple(v.shape), v.tobytes())
        if isinstance(v, (pd.DataFrame, pd.Series)):
            # A labelled frame is runtime input, not an immutable formula
            # literal. Keep plan traversal/hash keys cheap and hashable without
            # copying or serializing potentially multi-gigabyte panels.
            return ('ConstExpr', type(v).__name__, id(v))
        return ('ConstExpr', v)


# ═════════════════════════════════════════════════════════════════════════════
# 辅助：将标量/ndarray 转为 ConstExpr
# ═════════════════════════════════════════════════════════════════════════════

def _to_expr(value: Any) -> FactorExpr:
    """将非 FactorExpr 值包装为 ConstExpr，将 Parameter 转为 ParamRef。"""
    if isinstance(value, AlphaFactorExpr):
        return value
    from tools.parameters.Parameter import Parameter
    if isinstance(value, Parameter):
        return ParamRef(value)
    return ConstExpr(value)  # type: ignore[arg-type]


# ═════════════════════════════════════════════════════════════════════════════
# Layer 4: 滚动窗口算子
# ═════════════════════════════════════════════════════════════════════════════

# ═════════════════════════════════════════════════════════════════════════════
# RollingExpr (方案 B) — 惰性滚动窗口表达式节点
# ═════════════════════════════════════════════════════════════════════════════
