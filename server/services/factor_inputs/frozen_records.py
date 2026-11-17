"""Canonical frozen FactorParam records and their dependency graphs."""

from __future__ import annotations

from tools.factors.formula_identity import require_frozen_factor
from tools.parameters import FactorParam


def frozen_factor_dependency_record(value: dict) -> dict:
    """Keep canonical identity plus the source required by inline factors."""
    frozen = require_frozen_factor(value)
    source_kind = str(value.get('source_kind') or '').strip()
    is_configuration_local = value.get('temporary') is True or str(
        value.get('source_origin') or '',
    ) == 'test_inline'
    if not is_configuration_local:
        return frozen
    record = {
        **frozen,
        'temporary': True,
        'source_kind': source_kind or 'factor_library',
        'source_origin': 'test_inline',
        **({
            'transient_factor_id': str(value.get('transient_factor_id')),
        } if value.get('transient_factor_id') else {}),
    }
    if source_kind == 'transient':
        source_code = str(value.get('source_code') or '').strip()
        if not source_code:
            raise ValueError(f'当场源码嵌套因子缺少冻结源码: {frozen["alias"]}')
        record['source_code'] = source_code
    return record


def frozen_factor_record(value) -> dict | None:
    """Return a canonical frozen record while retaining its child links.

    UI transport values are dictionaries, while the engine may hand a caller
    a ``Factor`` object carrying ``frozen_identity``.  Both forms represent
    the same dependency node and must feed the same persistence path.
    """
    if isinstance(value, dict):
        raw = value
    else:
        identity = getattr(value, 'frozen_identity', None)
        if not isinstance(identity, dict):
            return None
        raw = {
            **identity,
            **{
                key: getattr(value, key)
                for key in (
                    'temporary', 'source_kind', 'source_origin',
                    'transient_factor_id', 'source_code',
                    'factor_dependencies',
                )
                if getattr(value, key, None) not in (None, '', [])
            },
        }
    if raw.get('schema_version') != 2 or not raw.get('identity'):
        return None
    record = frozen_factor_dependency_record(raw)
    dependencies = raw.get('factor_dependencies')
    if isinstance(dependencies, list) and dependencies:
        record['factor_dependencies'] = [
            dependency for dependency in dependencies
            if isinstance(dependency, dict)
        ]
    return record


def unique_frozen_factor_records(values) -> list[dict]:
    """Canonicalize factors without discarding configuration-local evidence.

    ``require_frozen_factor`` intentionally returns only the immutable v2
    identity.  That is correct for references, but a RunSpec also needs the
    source and flattened dependency graph of factors created inside the test
    configuration.  This helper keeps only those explicitly supported fields,
    recursively flattens dependencies, and rejects conflicting duplicates.
    """
    if values is None:
        return []
    if not isinstance(values, (list, tuple)):
        raise ValueError('frozen factors must be a list')

    ordered: list[dict] = []
    positions: dict[str, int] = {}
    visiting: set[str] = set()

    def add(raw: dict) -> dict:
        if not isinstance(raw, dict):
            raise ValueError('frozen factor must be an object')
        record = frozen_factor_dependency_record(raw)
        factor_ref = record['ref']
        if factor_ref in visiting:
            raise ValueError(f'FactorParam 依赖形成循环: {factor_ref}')
        visiting.add(factor_ref)
        dependencies: list[dict] = []
        dependency_refs: set[str] = set()
        for dependency in raw.get('factor_dependencies') or []:
            normalized = add(dependency)
            if normalized['ref'] not in dependency_refs:
                dependency_refs.add(normalized['ref'])
                dependencies.append({
                    key: value for key, value in normalized.items()
                    if key != 'factor_dependencies'
                })
        visiting.remove(factor_ref)
        if dependencies:
            record['factor_dependencies'] = dependencies

        index = positions.get(factor_ref)
        if index is None:
            positions[factor_ref] = len(ordered)
            ordered.append(record)
            return record
        merged = _merge_frozen_factor_records(ordered[index], record)
        ordered[index] = merged
        return merged

    for value in values:
        add(value)
    return ordered


def frozen_factor_records_from_values(values) -> list[dict]:
    """Collect and flatten every frozen Factor node found in parameter data."""
    records = []

    def visit(value) -> None:
        record = frozen_factor_record(value)
        if record is not None:
            records.append(record)
            for dependency in record.get('factor_dependencies') or []:
                visit(dependency)
            return
        if isinstance(value, dict):
            for child in value.values():
                visit(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                visit(child)

    visit(values)
    return unique_frozen_factor_records(records)


def hydrate_frozen_factor_params(
    values: dict | None, frozen_by_ref: dict[str, dict] | None,
) -> dict:
    """Replace opaque FactorParam refs with their complete frozen records.

    FactorFamily uses the value's alias while constructing a Factor alias, so
    an opaque ``factor:v2`` string would be rendered literally.  Hydration is
    only a temporary calculation input; persistence continues to store the
    opaque ref in ``identity.params``.
    """
    result = dict(values or {})
    for key, value in list(result.items()):
        if isinstance(value, str) and value.startswith('factor:v2:'):
            result[key] = (frozen_by_ref or {}).get(value, value)
    return result


def _merge_frozen_factor_records(left: dict, right: dict) -> dict:
    if require_frozen_factor(left) != require_frozen_factor(right):
        raise ValueError(
            'different frozen records share factor ref: '
            f'{left.get("ref") or right.get("ref")}',
        )
    result = dict(require_frozen_factor(left))
    for key in (
        'temporary', 'source_kind', 'source_origin',
        'transient_factor_id', 'source_code',
    ):
        left_value = left.get(key)
        right_value = right.get(key)
        if left_value not in (None, '') and right_value not in (None, '') \
                and left_value != right_value:
            raise ValueError(f'因子冻结来源冲突: {result["ref"]} ({key})')
        value = right_value if right_value not in (None, '') else left_value
        if value not in (None, ''):
            result[key] = value
    dependencies = unique_frozen_factor_records([
        *(left.get('factor_dependencies') or []),
        *(right.get('factor_dependencies') or []),
    ])
    if dependencies:
        result['factor_dependencies'] = [
            {key: value for key, value in item.items()
             if key != 'factor_dependencies'}
            for item in dependencies
        ]
    return result


def frozen_factor_dependencies(
    parameters, values: dict, frozen_by_ref: dict | None = None,
) -> list[dict]:
    """Flatten complete FactorParam records in stable parameter order.

    ``values`` may legitimately hold the canonical **opaque reference**
    (``factor:v2:``) instead of an inline record — that is the storage form the
    platform produces and the form a caller is allowed to send.  Such values are
    resolved through ``frozen_by_ref`` so every row keeps **its own** dependency
    graph; without this the caller falls back to whatever the whole
    configuration happens to carry, which is how a stale duplicate (same alias,
    different ref) leaked into a single row and tripped the alias-uniqueness
    guard on write.
    """
    records = []
    for param in parameters:
        value = values.get(param.alias)
        if not isinstance(param, FactorParam):
            continue
        record = frozen_factor_record(value)
        if record is None and frozen_by_ref:
            reference = value if isinstance(value, str) else str(
                getattr(value, 'factor_ref', '') or ''
            )
            if reference.startswith('factor:v2:'):
                record = frozen_factor_record(frozen_by_ref.get(reference))
        if record is not None:
            records.append(record)
    return unique_frozen_factor_records(records)


def referenced_dependency_records(frozen: dict | None, frozen_by_ref: dict) -> list[dict]:
    """本行**真正引用到**的依赖记录（按 ref 排序，输出稳定）。

    只认行自身 params 里出现的 ``factor:v2:`` 引用。绝不能退回「配置级并集」：
    并集里可能同时留着同一别名的旧、新两条身份，整体上报会撞平台的别名唯一性校验
    （实测 ``factor alias must be unique: TsHiPosPMDayScope|C:[119.0]|$F:30m``）。
    """
    referenced = {
        value for value in ((frozen or {}).get('params') or {}).values()
        if isinstance(value, str) and value.startswith('factor:v2:')
    }
    return [frozen_by_ref[ref] for ref in sorted(referenced) if ref in frozen_by_ref]


def sanitize_factor_record_dependencies(record: dict) -> dict:
    """Keep the complete referenced dependency graph in its existing shape.

    Sync stores a *flat* dependency list, whereas local records may contain a
    nested tree.  Both representations need the transitive closure of the
    record's parameter refs.  Never choose arbitrarily between two reachable
    identities with the same alias: that would change the formula being run.
    """
    if not isinstance(record, dict):
        return record
    dependencies = record.get('factor_dependencies')
    if not isinstance(dependencies, list) or not dependencies:
        return record

    by_alias: dict[str, set[str]] = {}

    def parameter_refs(item: dict) -> set[str]:
        params = (item.get('identity') or {}).get('params') or {}
        refs = {
            value for value in params.values()
            if isinstance(value, str) and value.startswith('factor:v2:')
        }
        for value in params.values():
            if not isinstance(value, str) or '|' not in value:
                continue
            candidates = by_alias.get(value.strip(), set())
            if len(candidates) > 1:
                raise ValueError(f'因子别名对应多个冻结身份，无法确定旧参数引用: {value}')
            refs.update(candidates)
        return refs

    by_ref: dict[str, dict] = {}

    def index(items: list) -> None:
        for item in items:
            if not isinstance(item, dict):
                continue
            ref = str(item.get('ref') or '')
            if ref:
                # A flat copy can coexist with a nested copy.  Prefer the
                # copy containing its children so the original tree survives.
                previous = by_ref.get(ref)
                if previous is None or (
                    not previous.get('factor_dependencies')
                    and item.get('factor_dependencies')
                ):
                    by_ref[ref] = item
            index(item.get('factor_dependencies') or [])

    index(dependencies)
    for ref, item in by_ref.items():
        alias = str(item.get('alias') or '')
        if alias:
            by_alias.setdefault(alias, set()).add(ref)
    roots = parameter_refs(record)
    roots.update(
        ref for ref, item in by_ref.items()
        if item.get('temporary') is True or item.get('source_code')
    )
    reachable: set[str] = set()
    visiting: set[str] = set()

    def visit(ref: str) -> None:
        if ref in visiting:
            raise ValueError(f'FactorParam 依赖形成循环: {ref}')
        if ref in reachable:
            return
        item = by_ref.get(ref)
        if item is None:
            raise ValueError(f'FactorParam 依赖记录缺失: {ref}')
        visiting.add(ref)
        for child_ref in sorted(parameter_refs(item)):
            visit(child_ref)
        visiting.remove(ref)
        reachable.add(ref)

    for ref in sorted(roots):
        visit(ref)

    aliases: dict[str, str] = {}
    for ref in sorted(reachable):
        alias = str(by_ref[ref].get('alias') or '')
        previous = aliases.setdefault(alias, ref) if alias else None
        if previous is not None and previous != ref:
            raise ValueError(f'因子别名对应多个被引用的冻结身份: {alias}')

    emitted: set[str] = set()

    def project(items: list) -> list[dict]:
        kept = []
        for item in items:
            if not isinstance(item, dict):
                continue
            ref = str(item.get('ref') or '')
            if ref not in reachable or ref in emitted:
                continue
            emitted.add(ref)
            child_items = project(item.get('factor_dependencies') or [])
            projected = dict(item)
            if child_items:
                projected['factor_dependencies'] = child_items
            else:
                projected.pop('factor_dependencies', None)
            kept.append(projected)
        return kept

    kept = project(dependencies)
    # A reachable record may occur only under a discarded legacy parent.
    # Keep the closure complete without expanding a flat graph into a tree.
    kept.extend(project([by_ref[ref] for ref in sorted(reachable - emitted)]))
    if kept:
        return {**record, 'factor_dependencies': kept}
    return {key: value for key, value in record.items() if key != 'factor_dependencies'}
