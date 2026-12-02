from typing import Optional, Any
from traderesearch_data.research.columns import ResearchColumn

from tools.decorators import factor_workspace
from tools.data.types import DataColumn, DataColumnRef, normalize_data_column
from tools.parameters.Parameter import Parameter, ValueSpace

_EXPR_SCHEMA = "traderesearch.data-column-expression"
_EXPR_VERSION = 2

@factor_workspace
class DataColumnParam(Parameter):
    input_help = (
        "填写原生 DataColumn（如 C、CA、V、TO、OI）、来源限定的数据列，或数据列组成的复合因子。"
    )

    @factor_workspace
    def __init__(self, alias: Optional[str] = None, default_value: Optional[Any] = None, *args, **kwargs):
        if hasattr(self, '_initialized'):
            return
        if default_value is not None:
            default_value = _normalize_data_column_parameter(default_value)
        else:
            try:
                from itertools import takewhile
                result = ''.join(takewhile(str.isalpha, alias)) if alias else ''
                default_value = _normalize_data_column_parameter(result.upper()) if alias else None
            except:
                pass

        space = ValueSpace(
            contains=lambda v: _is_valid_datacolumn(v),
            rectify=_normalize_data_column_parameter,
            alias=lambda v: (
                v.factor_name_token if isinstance(v, DataColumnRef)
                else v._get_alias() if _is_factor_expr(v)
                else {col: col.value for col in DataColumn}.get(v, str(v))
            ),
        )

        super().__init__(
            alias=alias,
            value_space=space,
            default_value=default_value,
            *args, **kwargs
        )

    @factor_workspace
    def col(self, col: Any):
        col = _normalize_data_column_parameter(col)
        return self.get_value_alias(col)


def _is_valid_datacolumn(value: Any) -> bool:
    if value is None:
        return True
    if _is_factor_expr(value) or isinstance(value, ResearchColumn):
        return True
    try:
        normalize_data_column(value)
        return True
    except Exception:
        return False


def _is_factor_expr(value: Any) -> bool:
    try:
        from alpha.factor import FactorExpr as AlphaFactorExpr
        return isinstance(value, AlphaFactorExpr)
    except (ImportError, AttributeError):
        return False


def _normalize_data_column_parameter(value: Any) -> Any:
    if value is None:
        return None
    if _is_factor_expr(value):
        return value
    if isinstance(value, ResearchColumn):
        from alpha.factor import ColumnRef
        return ColumnRef(value)
    if isinstance(value, dict) and value.get("schema") == _EXPR_SCHEMA:
        return _data_column_expression_from_manifest(value)
    return normalize_data_column(value)


def data_column_parameter_manifest(value: Any) -> Any:
    """Return a JSON-safe, source-preserving value for a data-column parameter."""
    if isinstance(value, ResearchColumn):
        return {"schema": _EXPR_SCHEMA, "version": _EXPR_VERSION,
                "expression": {"kind": "research_column", "column": value.manifest()}}
    if isinstance(value, DataColumnRef):
        return value.manifest()
    if isinstance(value, DataColumn):
        return value.value
    if not _is_factor_expr(value):
        return value

    from alpha.factor import (
        ColumnRef as AlphaColumnRef, ConstExpr as AlphaConstExpr,
        ContinuousAdjustmentExpr, FactorExpr as AlphaFactorExpr,
        FactorParam as AlphaFactorParam, ParamRef as AlphaParamRef,
        TypeParam as AlphaTypeParam,
    )
    from tools.factors.adapters.alpha.refs import ColumnRef, ConstExpr, ParamRef
    from tools.parameters.Parameter import FactorParam, FinRangeParam

    def encode_value(value: Any, parameter_stack: tuple[str, ...]) -> dict[str, Any]:
        if isinstance(value, DataColumnRef):
            return {"kind": "source_column", "column": value.manifest()}
        if isinstance(value, DataColumn):
            return {"kind": "native_column", "column": value.value}
        if _is_factor_expr(value):
            return encode(value, parameter_stack)
        if value is None or isinstance(value, (str, int, float, bool)):
            return {"kind": "constant", "value": value}
        raise TypeError("unsupported factor parameter default in data-column expression")

    def encode(expression: Any, parameter_stack: tuple[str, ...] = ()) -> dict[str, Any]:
        if isinstance(expression, (ColumnRef, AlphaColumnRef)):
            column = expression.column
            if isinstance(column, ResearchColumn):
                return {"kind": "research_column", "column": column.manifest()}
            if isinstance(column, DataColumnRef):
                return {"kind": "source_column", "column": column.manifest()}
            if isinstance(column, DataColumn):
                return {"kind": "native_column", "column": column.value}
        if isinstance(expression, (ParamRef, AlphaParamRef)):
            parameter = getattr(expression, "param", None) or expression.parameter
            alias = str(parameter.alias)
            if alias in parameter_stack:
                raise ValueError("cyclic parameter refs cannot be stored in a data-column expression")
            next_stack = (*parameter_stack, alias)
            if isinstance(parameter, FinRangeParam):
                choices = list(parameter._fin_values)
                if any(item is not None and not isinstance(item, (str, int, float, bool))
                       for item in choices):
                    raise TypeError("finite parameter choices must be JSON scalar values")
                default = parameter.default_value
                if default is not None and not isinstance(default, (str, int, float, bool)):
                    raise TypeError("finite parameter default must be a JSON scalar value")
                return {
                    "kind": "parameter_ref",
                    "parameter_type": "FinRangeParam",
                    "alias": alias,
                    "choices": choices,
                    "default": default,
                }
            if isinstance(parameter, (FactorParam, AlphaFactorParam)):
                default = parameter.default_value
                return {
                    "kind": "parameter_ref",
                    "parameter_type": "FactorParam",
                    "alias": alias,
                    "default": encode_value(default, next_stack),
                }
            if isinstance(parameter, AlphaTypeParam):
                default = parameter.default_value
                if default is not None and not isinstance(default, (str, int, float, bool)):
                    raise TypeError("type parameter default must be a JSON scalar value")
                return {
                    "kind": "parameter_ref",
                    "parameter_type": "TypeParam",
                    "alias": alias,
                    "default": default,
                }
            if isinstance(parameter, DataColumnParam):
                return {
                    "kind": "parameter_ref",
                    "parameter_type": "DataColumnParam",
                    "alias": alias,
                    "default": encode_value(parameter.default_value, next_stack),
                }
            raise TypeError(
                "DataColumnParam can only persist FactorParam, DataColumnParam, "
                "and finite adjustment parameter refs"
            )
        if isinstance(expression, (ConstExpr, AlphaConstExpr)):
            value = expression.value
            if value is None or isinstance(value, (str, int, float, bool)):
                return {"kind": "constant", "value": value}
        if isinstance(expression, ContinuousAdjustmentExpr):
            node = {
                "kind": "adjust_column",
                "operand": encode(expression.operand, parameter_stack),
                "policy": expression.operator.manifest(),
            }
            inputs = {}
            for role in (
                "direction", "ratio_numerator", "ratio_denominator",
                "bundle_adjusted_data", "reuse_source_data",
            ):
                child = getattr(expression, role)
                if child is None:
                    continue
                if isinstance(child, AlphaFactorExpr):
                    inputs[role] = encode(child, parameter_stack)
                elif child is None or isinstance(child, (str, int, float, bool)):
                    inputs[role] = {"kind": "constant", "value": child}
                else:
                    raise TypeError(f"unsupported {role} adjustment input")
            if inputs:
                node["inputs"] = inputs
            return node
        raise TypeError(
            "DataColumnParam can only persist a column ref or a supported "
            "Alpha adjustment expression"
        )

    return {
        "schema": _EXPR_SCHEMA,
        "version": _EXPR_VERSION,
        "expression": encode(value),
    }


def _data_column_expression_from_manifest(value: dict[str, Any]) -> Any:
    if set(value) != {"schema", "version", "expression"}:
        raise ValueError("invalid data-column expression fields")
    version = value.get("version")
    if version not in {1, _EXPR_VERSION}:
        raise ValueError("unsupported data-column expression version")

    from alpha.factor import TypeParam as AlphaTypeParam
    from tools.factors.adapters.alpha.adjustment import adjust_column
    from tools.factors.adapters.alpha.refs import ColumnRef, ConstExpr, ParamRef
    from tools.parameters.Parameter import FactorParam, FinRangeParam

    def decode(expression: Any) -> Any:
        if not isinstance(expression, dict):
            raise ValueError("data-column expression node must be an object")
        kind = expression.get("kind")
        if kind == "research_column" and set(expression) == {"kind", "column"}:
            from alpha.factor import ColumnRef as AlphaColumnRef
            return AlphaColumnRef(ResearchColumn.from_manifest(expression["column"]))
        if kind == "source_column" and set(expression) == {"kind", "column"}:
            return ColumnRef(DataColumnRef.from_value(expression["column"]))
        if kind == "native_column" and set(expression) == {"kind", "column"}:
            return ColumnRef(normalize_data_column(expression["column"]))
        if kind == "constant" and set(expression) == {"kind", "value"}:
            value = expression["value"]
            if value is not None and not isinstance(value, (str, int, float, bool)):
                raise ValueError("unsupported data-column constant")
            return ConstExpr(value)
        if kind == "parameter_ref":
            parameter_type = expression.get("parameter_type")
            alias = expression.get("alias")
            if not isinstance(alias, str) or not alias.strip():
                raise ValueError("parameter ref alias must be non-empty")
            if parameter_type == "FinRangeParam" and set(expression) == {
                "kind", "parameter_type", "alias", "choices", "default",
            }:
                choices = expression["choices"]
                default = expression["default"]
                if (not isinstance(choices, list)
                        or any(item is not None and not isinstance(item, (str, int, float, bool))
                               for item in choices)
                        or default is not None and not isinstance(default, (str, int, float, bool))):
                    raise ValueError("invalid finite parameter ref values")
                return ParamRef(FinRangeParam(
                    alias, value_space=choices, default_value=default,
                ))
            if parameter_type == "TypeParam" and set(expression) == {
                "kind", "parameter_type", "alias", "default",
            }:
                default = expression["default"]
                if default is not None and not isinstance(default, (str, int, float, bool)):
                    raise ValueError("invalid type parameter default")
                return ParamRef(AlphaTypeParam(alias, default))
            if parameter_type == "FactorParam" and set(expression) == {
                "kind", "parameter_type", "alias", "default",
            }:
                return ParamRef(FactorParam(
                    alias, default_value=decode_value(expression["default"]),
                ))
            if parameter_type == "DataColumnParam" and set(expression) == {
                "kind", "parameter_type", "alias", "default",
            }:
                return ParamRef(DataColumnParam(
                    alias, default_value=decode_value(expression["default"]),
                ))
            raise ValueError("unsupported parameter ref declaration")
        if (
            kind == "adjust_column"
            and set(expression) in (
                {"kind", "operand", "policy"},
                {"kind", "operand", "policy", "inputs"},
            )
        ):
            policy = expression["policy"]
            if not isinstance(policy, dict) or not policy:
                raise ValueError("adjustment policy must be a non-empty object")
            inputs = expression.get("inputs", {})
            if not isinstance(inputs, dict) or set(inputs) - {
                "direction", "ratio_numerator", "ratio_denominator",
                "bundle_adjusted_data", "reuse_source_data",
            }:
                raise ValueError("invalid adjustment input fields")
            ratio_inputs = {"direction", "ratio_numerator", "ratio_denominator"}
            if inputs and bool(set(inputs) & ratio_inputs) != ratio_inputs.issubset(inputs):
                raise ValueError("all adjustment inputs must be provided together")
            return adjust_column(
                decode(expression["operand"]),
                policy,
                **{name: decode(child) for name, child in inputs.items()},
            )
        raise ValueError("unsupported data-column expression node")

    def decode_value(value: Any) -> Any:
        expression = decode(value)
        from alpha.factor import ConstExpr as AlphaConstExpr, ColumnRef as AlphaColumnRef
        if isinstance(expression, (ConstExpr, AlphaConstExpr)):
            return expression.value
        if isinstance(expression, (ColumnRef, AlphaColumnRef)):
            return expression.column
        return expression

    return decode(value["expression"])


if __name__ == '__main__':
    C1 = DataColumnParam('C1')
    print(C1.col(DataColumn.CLOSE))
