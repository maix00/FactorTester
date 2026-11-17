"""Normalize FactorFamily inputs and project parameter rows for authoring."""

from __future__ import annotations

import re
from alpha.factor import ConstExpr

from tools.cli.release.research_reporting.references.factor_formula import (
    build_factor_reference,
)
from tools.factors.formula_identity import freeze_factor_identity
from tools.factors.formula_identity import require_frozen_factor
from tools.parameters import DataColumnParam, FactorParam, FinRangeParam, TypeParam
from tools.parameters.DataColumnParam import data_column_parameter_manifest
from alpha.factor.presentation.serialized_formula import RESOLVED_MATH_EXPR_VERSION
from server.services.factor_inputs.frozen_records import (
    frozen_factor_dependencies,
    frozen_factor_record,
    referenced_dependency_records,
)


def _coerce_transport_value(param, value):
    """Convert text controls for numeric TypeParam values before validation."""
    if isinstance(param, DataColumnParam):
        return param._value_space.rectify(value)
    if isinstance(param, FinRangeParam) and isinstance(value, str):
        choices = getattr(param, "value_space", ())
        if any(type(choice) is bool for choice in choices):
            normalized = value.strip().lower()
            if normalized in {"true", "1"}:
                return True
            if normalized in {"false", "0"}:
                return False
    if not isinstance(param, TypeParam) or not isinstance(value, str):
        return value

    if isinstance(param, FactorParam):
        default = getattr(param, 'default_value', None)
        if isinstance(default, ConstExpr):
            try:
                if isinstance(default.value, bool):
                    normalized = value.strip().lower()
                    if normalized in {'true', '1'}:
                        return True
                    if normalized in {'false', '0'}:
                        return False
                    return value
                if isinstance(default.value, int):
                    return int(value.strip())
                if isinstance(default.value, float):
                    return float(value.strip())
            except ValueError:
                return value
        # Every FactorParam accepts a numeric ConstExpr, including parameters
        # whose default is None or a factor/data-column reference. Keep
        # non-numeric strings deferred so aliases still resolve normally.
        stripped = value.strip()
        if re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?', stripped):
            try:
                return float(stripped) if any(mark in stripped.lower() for mark in ('.', 'e')) else int(stripped)
            except ValueError:
                return value

    typ = getattr(param, '_typ', None)
    if typ is None:
        return value
    types = typ if isinstance(typ, tuple) else (typ,)
    default_type = type(getattr(param, 'default_value', None))
    try:
        if default_type is int and int in types:
            return int(value.strip())
        if float in types:
            return float(value.strip())
        if int in types:
            return int(value.strip())
    except ValueError:
        return value
    return value


def freeze_factor_param_alias(param, value) -> dict | None:
    """FactorParam 槽位填的是**因子别名**时，由代码解析并冻结成规范记录。

    平台的既有形态是 ``factor:v2:`` ref（唯一标识）。调用方（API / CLI / 前端）应当只给出
    别名，ref 必须由代码派生 —— 不能要求调用方手写，否则会像手工拼接那样写出别名形态的行，
    使冻结侧与校验侧对同一行算出不同的 self_formula_fingerprint。

    取名与做法都对齐平台既有的一环：``editor_routes._freeze_validated_factor``
    （解析 → 冻结 → 返回规范记录）。

    只处理「确实指向一个因子」的取值：别名带 ``|`` 参数段；列引用与常值（例如 ``'2m'``、
    ``'CA'``）不参与解析，按原样存储。
    """
    if not isinstance(param, FactorParam) or not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text.startswith('factor:v2:') or '|' not in text:
        return None
    from tools.factors.factor_param_resolution import resolve_factor_param_value

    # 带参数段的 FactorParam 字符串已经明确声明为因子别名。解析器不可用、
    # 源码缺失或身份不一致都必须阻止写入，不能静默退回可变别名。
    resolved = resolve_factor_param_value(text)
    if resolved is None:
        raise ValueError(f"FactorParam alias could not be resolved: {text}")
    record = frozen_factor_record(resolved)
    if record is None:
        record = _frozen_record_from_resolved_factor(resolved, text)
    return record


def _frozen_record_from_resolved_factor(resolved, text: str) -> dict:
    """把解析得到的 Factor 对象冻结成规范记录（与 editor_routes 同一构造）。

    解析器按契约返回 Factor 对象；冻结所需的 owner、家族、表达式与当前取值都在对象上
    （``owner_ref`` / 家族实例 / ``expr`` / ``_source_expr`` / ``_params_list``），
    因此不必依赖调用方补参数，也不能因为「拿不到记录」就退回别名存储。
    """
    from tools.factors.formula_identity import freeze_factor_identity

    family = (
        getattr(resolved, 'factor_family', None)
        or getattr(resolved, '_family', None)
        or getattr(resolved, 'family', None)
    )
    if family is None or not getattr(family, 'alias', None):
        raise ValueError(f"FactorParam alias resolved without a family: {text}")
    expression = getattr(resolved, '_source_expr', None) or resolved.expr
    applied = {}
    for candidate in (getattr(family, '_params_list', None) or []):
        if isinstance(candidate, dict):
            applied = candidate
    owner_ref = str(getattr(resolved, 'owner_ref', '') or '').strip()
    if not owner_ref:
        raise ValueError(f"FactorParam alias resolved without owner_ref: {text}")
    # 记录必须**自洽**：校验侧会用 identity.params 重新渲染，并要求渲染结果逐字等于 alias。
    # 因此 params 要由「输入别名解析后归一化」得到（而不是取家族当前值，那会渲染成
    # P:[CLOSE_ADJUSTED] 这类平台写法的别名，与作者写的 P:[CA] 对不上）。
    parsed = family.parse_alias(text)
    normalized_input = normalize_factor_param_row(family, parsed)
    canonical_alias = str(family.get_alias(**normalized_input))
    return freeze_factor_identity(
        owner_ref=owner_ref,
        family_alias=str(family.alias).strip(),
        factor_alias=canonical_alias,
        family_formula_fingerprint=family.expr.semantic_fingerprint(),
        self_formula_fingerprint=expression.semantic_fingerprint(),
        params={
            p.alias: factor_param_value_storage(p, normalized_input.get(p.alias))
            for p in family.params
        },
    )


def normalize_factor_param_rows(factor_family, params_list: list) -> list:
    normalized_rows = []
    for params in params_list:
        if not isinstance(params, dict):
            raise ValueError('参数行必须是对象')
        normalized = factor_family._normalize_param_kwargs(**params)
        normalized = {
            alias: _coerce_transport_value(factor_family.params_dict[alias], value)
            for alias, value in normalized.items()
        }
        factor_family._check_in_space(**normalized)
        row = {}
        for p in factor_family.params:
            if p.alias in normalized:
                # Keep a frozen Factor record as transport data.  Rectifying
                # it through FactorParam would turn it into a FactorExpr and
                # lose the dependency identity before the caller serializes
                # the row.
                frozen = (
                    frozen_factor_record(normalized[p.alias])
                    if isinstance(p, FactorParam) else None
                )
                if frozen is None:
                    # 调用方给的是别名：这里解析并冻结成规范记录（ref 由代码派生）。
                    frozen = freeze_factor_param_alias(p, normalized[p.alias])
                v = frozen if frozen is not None else p._value_space.rectify(
                    normalized[p.alias]
                )
            else:
                v = p.default_value
            row[p.alias] = v
        normalized_rows.append(row)
    return normalized_rows


def normalize_factor_param_row(factor_family, params: dict) -> dict:
    return normalize_factor_param_rows(factor_family, [params])[0]


def factor_param_value_display(param, value) -> str:
    if value is None:
        return ''
    try:
        return param._value_space.alias(value)
    except Exception:
        return str(value)


def factor_param_value_storage(param, value):
    """Store parameter values as JSON-safe, identity-preserving data."""
    if isinstance(param, DataColumnParam):
        return data_column_parameter_manifest(value)
    if isinstance(param, FinRangeParam) and type(value) is bool:
        return value
    if isinstance(param, FactorParam):
        frozen = frozen_factor_record(value)
        if frozen is not None:
            return frozen['ref']
        if isinstance(value, ConstExpr):
            return value.value
        # A runtime Factor resolved from a frozen record keeps its immutable
        # identity on the object.  Accept it here too so callers that already
        # resolved a value do not silently fall back to a mutable alias.
        factor_ref = str(getattr(value, 'factor_ref', '') or '').strip()
        if factor_ref.startswith('factor:v2:'):
            return factor_ref
    return factor_param_value_display(param, value)


def build_factor_rows(factor_family, params_list: list) -> list:
    """Build factor row payload for parameter table rendering."""
    factors = factor_family.get_factors(params_list=params_list)
    rows = []
    for idx, (factor, row) in enumerate(zip(factors, params_list)):
        display_params = {
            p.alias: factor_param_value_display(p, row.get(p.alias))
            for p in factor_family.params
        }
        rows.append({
            'index': idx,
            'factor_alias': factor.alias,
            'params': display_params,
        })
    return rows


def serialize_factor_param_rows(factor_family, params_list: list) -> list:
    """Normalize rows, then store JSON-safe value aliases."""
    normalized_rows = normalize_factor_param_rows(factor_family, params_list)
    rows = []
    seen_aliases = set()
    for idx, row in enumerate(normalized_rows):
        factor_alias = factor_family.get_alias(**row)
        if factor_alias in seen_aliases:
            continue
        seen_aliases.add(factor_alias)
        item = {
            p.alias: factor_param_value_storage(p, row.get(p.alias))
            for p in factor_family.params
        }
        # 保留条目级 category（如果原始 params_list 中提供）
        if idx < len(params_list) and isinstance(params_list[idx], dict):
            cat = (params_list[idx].get('category') or '').strip()
            if cat:
                item['category'] = cat
        rows.append(item)
    return rows


def build_factor_param_item(
    factor_family,
    params: dict,
    row_idx: int,
    owner_acct: dict,
    current_username: str,
    meta: dict | None = None,
    config: dict | None = None,
) -> dict:
    meta = meta or {}
    config = config or {}
    owner_username = owner_acct.get('username') or ''
    normalized_row = normalize_factor_param_row(factor_family, params)
    params_display = []
    for parameter in factor_family.params:
        value = normalized_row.get(parameter.alias)
        row = {
            'alias': parameter.alias,
            'value': factor_param_value_display(parameter, value),
        }
        if isinstance(parameter, DataColumnParam):
            stored = factor_param_value_storage(parameter, value)
            if isinstance(stored, dict):
                # Keep the human-facing alias short while giving editors the
                # exact Bundle/node/product reference needed to round-trip it.
                row['value_ref'] = stored
        params_display.append(row)
    source = meta.get('source') or 'unknown'
    family_alias = getattr(factor_family, 'alias', None) or meta.get('name') or ''
    factor = factor_family.get_factor(**normalized_row)
    expression = getattr(factor, '_source_expr', None) or factor.expr
    family_formula_fingerprint = factor_family.expr.semantic_fingerprint()
    self_formula_fingerprint = expression.semantic_fingerprint()
    metadata = (
        config.get('metadata')
        if isinstance(config.get('metadata'), dict) else {}
    )
    owner_ref = str(
        metadata.get('factor_owner_ref')
        or ('public' if source == 'public' else owner_username)
    ).strip()
    factor_ref = build_factor_reference(
        owner_ref=owner_ref,
        family_alias=family_alias,
        factor_alias=str(factor.alias),
        family_formula_fingerprint=family_formula_fingerprint,
        self_formula_fingerprint=self_formula_fingerprint,
    )
    frozen = freeze_factor_identity(
        owner_ref=owner_ref,
        family_alias=family_alias,
        factor_alias=str(factor.alias),
        family_formula_fingerprint=family_formula_fingerprint,
        self_formula_fingerprint=self_formula_fingerprint,
        params={
            p.alias: factor_param_value_storage(
                p, normalized_row.get(p.alias),
            )
            for p in factor_family.params
        },
    )
    frozen_map = {
        str(item.get('ref')): item
        for item in (metadata.get('factor_dependencies') or [])
        if isinstance(item, dict) and str(item.get('ref') or '').startswith('factor:v2:')
    }
    dependency_records = frozen_factor_dependencies(
        factor_family.params, normalized_row, frozen_by_ref=frozen_map,
    )
    if not dependency_records:
        dependency_records = referenced_dependency_records(frozen, frozen_map)
    from server.services.factor_inputs.instance_metadata import (
        build_factor_instance_metadata,
    )
    instance_metadata = build_factor_instance_metadata(
        factor_family, factor, normalized_row,
        factor_dependencies=dependency_records,
        username=current_username,
    )
    # 条目级 category 优先于因子家族 meta category
    row_category = params.get('category', '') if isinstance(params, dict) else ''
    family_category = meta.get('category') or ''
    return {
        **frozen,
        'id': f"{owner_username}:{getattr(factor_family, 'alias', '')}:{config.get('id')}:{row_idx}",
        'factor_ref': factor_ref,
        'factor_alias': str(factor.alias),
        'factor_family_alias': family_alias,
        'factor_family_id': meta.get('id') or getattr(factor_family, 'alias', ''),
        'factor_family_name': meta.get('name') or getattr(factor_family, 'alias', ''),
        'chinese_name': meta.get('chinese_name') or '',
        'description': meta.get('description')
        or getattr(factor_family, 'description', '') or '',
        # math_expr = 因子家族的_LATEX模板_（自包含，参数以 \textcolor{red}{alias} 占位，
        # 尚未做参数替换/嵌套叠加）。TOKEN preview 用它当起点。
        # resolved_math_expr = 参数解析+嵌套因子叠加后的完整公式（前端查看模式渲染）。
        # 注意：math_expr 是"模板/输入"，resolved_math_expr 是"最终/输出"，勿混用。
        'math_expr': meta.get('math_expr')
        or getattr(factor_family, 'math_expr', '') or '',
        'resolved_math_expr': instance_metadata['resolved_math_expr'],
        'resolved_math_expr_version': RESOLVED_MATH_EXPR_VERSION,
        'category': row_category or family_category,
        'source': source,
        'source_label': '公共因子' if source == 'public' else ('自定义因子' if source == 'custom' else '未知来源'),
        'template_id': config.get('id') or '',
        'template_name': config.get('name') or '未命名配置',
        'template_row_index': row_idx,
        'params': params_display,
        'factor_params': params_display,
        'parameter_definitions': instance_metadata['parameter_definitions'],
        'factor_dependencies': dependency_records,
        'params_count': len(params_display),
        'owner_username': owner_username,
        'owner_alias': owner_acct.get('alias') or owner_username,
        'owner_organization_id': owner_acct.get('organization_id') or '',
        'owner_organization_name': owner_acct.get('organization_name') or '',
        'can_edit': owner_username == current_username,
        'updated_at': config.get('updated_at') or '',
        'metadata': metadata,
        'note': metadata.get('note') or '',
        'research_report': metadata.get('research_report') or '',
        'factor_owner_ref': owner_ref,
        'family_formula_fingerprint': family_formula_fingerprint,
        'self_formula_fingerprint': self_formula_fingerprint,
    }
