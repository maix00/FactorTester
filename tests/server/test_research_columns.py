"""Non-Bar source identity, clocks, catalog and actual Rust factor boundary."""
from copy import deepcopy
from dataclasses import replace

import pytest
from traderesearch_data.bundles import (BundleManifest, BundleMember, BundleDataColumn,
                                       ProductBinding, UpdatePolicy, bundle_content_fingerprint)
from traderesearch_data.execution import BundleInstallation
from traderesearch_data.research.columns import ResearchColumn, digest, read_column
from traderesearch_data.research.catalog import product_catalog


def fixture():
    member = BundleMember('nav', 'market_data', 'example.nav.v1', None, (),
                          UpdatePolicy('immutable_snapshot', 'content_digest', None, 'frozen_input'), (),
                          (BundleDataColumn('nav', 'float64', 'unit_nav', None, 'NAV', None),))
    bundle = BundleManifest('example', '1', 'Example', 'user', 'server', (), (member,),
                            tuple(ProductBinding(p, 'nav', p) for p in ('A', 'C', 'B')))
    installation = BundleInstallation('authority', 'node1', 'install1', 'example', '1',
                                      bundle_content_fingerprint(bundle), 'owner')
    selection = ResearchColumn(installation, 'nav', 'nav', 'snapshot', 'revision',
                               ('A', 'C', 'B'), 'observed_retrospective')
    rows = [dict(product_ref=p, economic_date=d, unit_nav=v, source_ref='source:1',
                 published_at='2026-01-02T01:00:00Z', available_at='2026-01-02T02:00:00Z')
            for d, values in [('2026-01-01', (2., 2., 3.)), ('2026-01-02', (1., None, 2.))]
            for p, v in zip(selection.products, values)]

    class Reader:
        def read(self, member_id, **kwargs):
            return {'rows': deepcopy(rows), 'read_receipt': {
                'member_id': member_id, **kwargs, 'snapshot_id': 'snapshot',
                'content_revision': 'revision', 'normalized_rows_sha256': digest(rows),
                'rows': len(rows), 'snapshot_observation_proof_at': '2026-01-03T00:00:00Z'}}
    return bundle, selection, rows, Reader()


def test_freeze_node_member_and_content_and_reject_undeclared_columns():
    bundle, selection, rows, reader = fixture()
    actual = read_column(bundle, reader, selection)
    assert actual['rows'] == rows
    assert actual['historical_availability_claimed'] is False
    assert replace(selection, installation=replace(selection.installation, node_id='node2')).ref != selection.ref
    assert replace(selection, content_revision='new').ref != selection.ref
    with pytest.raises(ValueError, match='identity changed'):
        read_column(replace(bundle, version='2'), reader, selection)
    with pytest.raises(ValueError, match='declare'):
        read_column(bundle, reader, replace(selection, column_key='close'))
    with pytest.raises(ValueError, match='not bound'):
        read_column(bundle, reader, replace(selection, products=('unknown',)))
    with pytest.raises(ValueError, match='budget'):
        read_column(bundle, reader, selection, max_rows=1)


def test_unknown_future_and_naive_clocks_never_leak_into_pit():
    bundle, selection, rows, reader = fixture()
    pit = replace(selection, mode='point_in_time', as_of='2026-01-03T00:00:00Z')
    assert len(read_column(bundle, reader, pit)['rows']) == 6
    rows[0]['available_at'] = None
    with pytest.raises(ValueError, match='availability'):
        read_column(bundle, reader, pit)
    rows[0]['available_at'] = '2027-01-01T00:00:00Z'
    with pytest.raises(ValueError, match='availability'):
        read_column(bundle, reader, pit)
    with pytest.raises(ValueError, match='offset'):
        replace(selection, mode='point_in_time', as_of='2026-01-03T00:00:00')
    with pytest.raises(ValueError, match='capture'):
        read_column(bundle, reader, replace(selection, mode='observed_after_capture', as_of='2026-01-03T00:00:00Z'))


def test_source_checksum_and_duplicate_revisions_fail():
    bundle, selection, rows, reader = fixture()
    rows.append(dict(rows[0]))
    with pytest.raises(ValueError, match='revision'):
        read_column(bundle, reader, selection)


def test_catalog_keeps_proxy_parent_status_and_independent_taxonomies():
    products = [dict(product_ref='portfolio-proxy', source_ref='source:1', identity_status='unverified'),
                dict(product_ref='A', parent_product_ref='portfolio-proxy',
                     parent_relation_status='name_proxy_not_official', source_ref='source:1'),
                dict(product_ref='C', parent_product_ref='portfolio-proxy',
                     parent_relation_status='name_proxy_not_official', source_ref='source:1')]
    relations = [dict(product_ref='A', relation_kind='classification', taxonomy_id=tax,
                      taxonomy_version='1', category_id='any-source-label', rule_version='1', source_ref='source:1')
                 for tax in ('source-default', 'user-custom')]
    result = product_catalog(products, relations)
    assert len(result['products']) == 3
    assert len(result['parent_relations']) == len(result['classifications']) == 2
    assert result['parent_relations'][0]['status'] == 'name_proxy_not_official'
    products[0]['parent_product_ref'] = 'A'
    products[0]['parent_relation_status'] = 'invalid'
    with pytest.raises(ValueError, match='cyclic'):
        product_catalog(products, relations)


def test_generic_non_bar_factor_ranking_is_alpha_rust_not_python(monkeypatch):
    from alpha.factor import ColumnRef
    from server.jobs.factor_analysis.research_columns import evaluate_columns
    bundle, selection, _, reader = fixture()
    data = read_column(bundle, reader, selection)
    # Supplying audited column_inputs must avoid Python column evaluation entirely.
    monkeypatch.setattr(ColumnRef, '_evaluate', lambda *a: pytest.fail('Python column fallback'))
    expression = ColumnRef(selection).cs_ordinal_rank(ascending=False)
    result = evaluate_columns([data], [expression])[0]
    assert result.iloc[0].tolist() == [2., 3., 1.]
    assert result.iloc[1, 0] == 2 and result.iloc[1, 2] == 1
    assert result.iloc[1, 1] != result.iloc[1, 1]  # missing stays NaN
    with pytest.raises(ValueError, match='budget'):
        evaluate_columns([data], [expression], max_cells=1)
    data['rows'][0]['unit_nav'] = 999
    with pytest.raises(ValueError, match='changed'):
        evaluate_columns([data], [expression])


def test_catalog_reader_preserves_installation_and_rejects_changed_receipt():
    from traderesearch_data.research.catalog import read_catalog
    bundle, selection, _, _ = fixture()
    bundle = replace(bundle, members=(replace(bundle.members[0], id='identity', kind='instrument_definitions', data_columns=()),))
    installation = replace(selection.installation, bundle_fingerprint=bundle_content_fingerprint(bundle))

    class Reader:
        def read(self, member_id, **kwargs):
            rows = [dict(product_ref='A', source_ref='source:1')]
            return {'rows': rows, 'read_receipt': dict(member_id=member_id, **kwargs,
                    snapshot_id='snapshot', content_revision='revision', rows=1, normalized_rows_sha256=digest(rows))}

    result = read_catalog(bundle, installation, Reader(), snapshot_id='snapshot', content_revision='revision', identity_members=('identity',))
    assert result['installation']['node_id'] == 'node1'
    assert not result['historical_availability_claimed']
    with pytest.raises(ValueError, match='receipt'):
        read_catalog(bundle, installation, Reader(), snapshot_id='changed', content_revision='revision', identity_members=('identity',))


def test_rust_cross_section_is_prefix_causal_and_retains_source_gaps():
    from alpha.factor import ColumnRef
    from server.jobs.factor_analysis.research_columns import evaluate_columns
    bundle, selection, rows, reader = fixture()
    expression = ColumnRef(selection).cs_ordinal_rank(ascending=False)
    first = evaluate_columns([read_column(bundle, reader, selection)], [expression])[0]
    rows[-1]['unit_nav'] = 1e100
    changed = evaluate_columns([read_column(bundle, reader, selection)], [expression])[0]
    assert first.iloc[0].equals(changed.iloc[0])
    rows[:] = rows[:3]
    prefix = evaluate_columns([read_column(bundle, reader, selection)], [expression])[0]
    assert prefix.iloc[0].equals(first.iloc[0])


def test_tampered_reader_checksum_is_not_accepted():
    bundle, selection, _, reader = fixture()
    response = reader.read('nav', mode=selection.mode, as_of=selection.as_of)
    response['rows'][0]['unit_nav'] = 42

    class ChangedReader:
        def read(self, *args, **kwargs):
            return response

    with pytest.raises(ValueError, match='checksum'):
        read_column(bundle, ChangedReader(), selection)


def test_frozen_economic_window_and_immutable_product_scope():
    bundle, selection, _, reader = fixture()
    with pytest.raises(ValueError, match='unique explicit'):
        replace(selection, products=['A', 'C'])
    with pytest.raises(ValueError, match='ordered'):
        replace(selection, start='2026-01-03', end='2026-01-01')
    with pytest.raises(ValueError, match='civil dates'):
        replace(selection, start='20260101')
    with pytest.raises(ValueError, match='interval'):
        read_column(bundle, reader, replace(selection, start='2026-01-02'))


@pytest.mark.parametrize("unit", ["CNY_per10000_shares", "CNY_per_10000_shares"])
def test_income_input_keeps_per_10000_values_and_all_90_natural_dates(unit):
    """Income is an observed numeric input, never an inferred return/NAV series."""
    from datetime import date, timedelta
    from alpha.factor import ColumnRef
    from server.jobs.factor_analysis.research_columns import evaluate_columns
    bundle, selection, rows, reader = fixture()
    member = replace(bundle.members[0], id='income', data_type='example.income.v1',
                     data_columns=(BundleDataColumn('realized_income', 'float64', 'income', None, 'Income', None),))
    bundle = replace(bundle, members=(member,), product_bindings=(ProductBinding('A', 'income', 'A'),))
    selection = replace(selection, member_id='income', column_key='realized_income', products=('A',),
        installation=replace(selection.installation, bundle_fingerprint=bundle_content_fingerprint(bundle)))
    days = [(date(2026, 9, 3) + timedelta(days=i)).isoformat() for i in range(90)]
    values = [0.5 + i / 100 for i in range(90)]
    rows[:] = [dict(product_ref='A', economic_date=day, income=value,
                   unit=unit, face_value=None, capitalization_contract_verified=False,
                   source_ref='synthetic-income') for day, value in zip(days, values)]
    loaded = read_column(bundle, reader, selection)
    result = evaluate_columns([loaded], [ColumnRef(selection)])[0]
    assert [day.date().isoformat() for day in result.index] == days
    assert result['A'].tolist() == values
    assert any(day.weekday() == 5 for day in result.index)
    assert any(day.weekday() == 6 for day in result.index)
    assert all(row['unit'] == unit and row['face_value'] is None for row in loaded['rows'])
    assert not loaded['historical_availability_claimed']
