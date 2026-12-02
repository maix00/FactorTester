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
