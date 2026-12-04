"""Adapt audited non-Bar columns to the existing Alpha Rust factor compiler.

Economic dates form the calculation axis. They are not publication timestamps,
exchange sessions, OHLC bars or instructions to a trading engine.
"""
from __future__ import annotations


def evaluate_columns(inputs, expressions, *, max_cells=2_000_000):
    import math
    import numpy as np
    import pandas as pd
    from alpha.factor import ColumnRef, EvalContext
    from alpha.factor.compiler import compile_plan
    from alpha.factor.timeline import from_observed
    from traderesearch_data.research.columns import ResearchColumn

    if not inputs or not expressions:
        raise ValueError('nonempty bound columns and factor expressions required')
    products = tuple(dict.fromkeys(p for data in inputs for p in data['binding']['products']))
    dates = sorted({row['economic_date'] for data in inputs for row in data['rows']})
    if len(products) * len(dates) * len(inputs) > max_cells:
        raise ValueError('research panel cell budget exceeded')
    index = pd.DatetimeIndex(dates, name='economic_date')
    if not len(index):
        raise ValueError('no rows with the requested availability evidence')
    columns = {}
    observed = pd.DataFrame(False, index=index, columns=products)
    for data in inputs:
        from traderesearch_data.execution import BundleInstallation
        from traderesearch_data.research.columns import digest
        binding = dict(data['binding'])
        if binding.pop('schema_version') != 1:
            raise ValueError('unsupported research column binding')
        binding['installation'] = BundleInstallation(**binding['installation'])
        binding['products'] = tuple(binding['products'])
        selection = ResearchColumn(**binding)
        if selection.ref != data['column_ref'] or digest(data['rows']) != data['selected_rows_sha256']:
            raise ValueError('audited research input changed')
        key = ColumnRef(selection)._structural_key()
        if key in columns:
            raise ValueError('duplicate source-qualified research input')
        panel = pd.DataFrame(np.nan, index=index, columns=products)
        seen = set()
        for row in data['rows']:
            product, day = row['product_ref'], pd.Timestamp(row['economic_date'])
            if product not in selection.products or (product, day) in seen:
                raise ValueError('input product scope or revision changed')
            seen.add((product, day))
            value = row[data['source_column']]
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not math.isfinite(value)):
                raise ValueError('factor input must be a finite numeric value or missing')
            panel.loc[day, product] = np.nan if value is None else value
            observed.loc[day, product] = True
        columns[key] = panel
    timeline = from_observed(index, products, index, observed)
    context = EvalContext(products=products, column_inputs=columns, timeline=timeline)
    outputs = compile_plan(expressions, context)
    if outputs is None:
        raise ValueError('factor has no Alpha Rust plan')
    return outputs


def bound_expressions(payload):
    """Use the ordinary frozen factor resolver; no parallel expression language."""
    from alpha.factor import walk_expression, ColumnRef
    from traderesearch_data.research.columns import ResearchColumn
    from server.services.run_spec_resolution.factors import RunFactorResolver

    factors = payload.get('factors') or []
    factor_ref = payload.get('factor_ref')
    if not factor_ref or not factors:
        raise ValueError('frozen research factor and complete dependencies required')
    factor = RunFactorResolver(owner=payload['_owner'], frozen_factors=factors,
                               external_factor_artifacts=payload.get('external_factor_artifacts')).resolve(factor_ref=factor_ref)
    # FactorFamily.resolve performs the normal FactorParam substitution.
    expression = factor._func_expr
    selections = {}
    for node in walk_expression(expression):
        if isinstance(node, ColumnRef):
            if not isinstance(node.column, ResearchColumn):
                raise ValueError('non-Bar research requires explicitly bound research column leaves')
            selections[node.column.ref] = node.column
    if not selections:
        raise ValueError('research factor has no frozen non-Bar input')
    return factor, expression, tuple(selections.values())


def plan_columns(payload):
    from sources.research import installations, describe_column
    _, _, selections = bound_expressions(payload)
    installed = {installation: (bundle, config) for bundle, installation, config in installations(payload['_owner'])}
    for selection in selections:
        if selection.installation.owner != payload['_owner']:
            raise PermissionError('research input belongs to another principal')
        if selection.installation not in installed:
            raise ValueError('research input is not installed on this node')
        bundle, config = installed[selection.installation]
        if (config['snapshot_id'], config['content_revision']) != (selection.snapshot_id, selection.content_revision):
            raise ValueError('research input revision changed')
        member = next((m for m in bundle.members if m.id == selection.member_id), None)
        if member is None or not any(c.key == selection.column_key for c in member.data_columns):
            raise ValueError('research source column is not declared')
        bound = {p.product_ref for p in bundle.product_bindings if p.member_id == member.id}
        if not set(selection.products) <= bound:
            raise ValueError('research product is not bound to this member')
    return {'kind': 'factor_evaluation', 'input_kind': 'research_columns',
            'factor_ref': payload['factor_ref'], 'factors': payload['factors'],
            'products': sorted({p for s in selections for p in s.products}),
            'research_columns': [s.manifest() for s in selections],
            'column_semantics': [{"column_ref": s.ref, "semantics": describe_column(s, owner=payload['_owner'])} for s in selections]}, []


def run_columns(payload, *, include_series):
    from sources.research import resolve, describe_column
    from traderesearch_data.research.columns import read_column
    factor, expression, selections = bound_expressions(payload)
    resolved = [resolve(selection, owner=payload['_owner']) for selection in selections]
    inputs = [read_column(bundle, reader, selection) for (bundle, reader), selection in zip(resolved, selections, strict=True)]
    output = evaluate_columns(inputs, [expression])[0]
    import numpy as np
    finite = np.isfinite(output.to_numpy())
    result = {'schema_version': 1, 'input_kind': 'research_columns', 'factor_ref': payload['factor_ref'],
              'factor_alias': factor.alias, 'rows': len(output), 'products': list(output.columns),
              'finite_values': int(finite.sum()), 'missing_values': int((~finite).sum()),
              'source_evidence': [{**{k: data[k] for k in ('column_ref', 'binding', 'source_receipt', 'selected_rows_sha256')},
                                   'column_semantics': describe_column(selection, owner=payload['_owner'])}
                                  for data, selection in zip(inputs, selections, strict=True)],
              'historical_availability_claimed': all(s.mode == 'point_in_time' for s in selections),
              'orders': 0}
    if include_series:
        from traderesearch_data.research.catalog import read_catalog
        labels = {}
        for (bundle, reader), selection in zip(resolved, selections, strict=True):
            members = tuple(m.id for m in bundle.members if m.kind == 'instrument_definitions')
            if members:
                catalog = read_catalog(bundle, selection.installation, reader, snapshot_id=selection.snapshot_id,
                    content_revision=selection.content_revision, identity_members=members)
                for item in catalog['products']:
                    if item['product_ref'] in selection.products:
                        labels.setdefault(item['product_ref'], item.get('name') or item.get('current_name') or item['product_ref'])
        result['factor_series'] = {'schema_version': 1, 'input_kind': 'research_columns',
            'source_evidence': result['source_evidence'], 'historical_availability_claimed': result['historical_availability_claimed'], 'series': [
            {'product': str(product), 'desc': labels.get(str(product), str(product)), 'factor_ref': payload['factor_ref'], 'factor_alias': factor.alias, 'dates': [d.date().isoformat() for d in output.index],
             'values': [float(v) if np.isfinite(v) else None for v in output[product]]}
            for product in output.columns]}
    return result
