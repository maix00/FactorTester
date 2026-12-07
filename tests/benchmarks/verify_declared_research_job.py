"""Isolated local formal Job acceptance with an existing trusted fund handoff.

Uses real source bytes, Alpha Rust, normal planner/worker and persistent artifacts.
This directly invokes dispatch handlers: it does NOT certify RabbitMQ or Keycloak.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3


def factor_payload(selection, state, *, family_alias="ObservedFundRank", source_code=None):
    from tools.factors.alias_validator import factor_formula_identity
    from tools.cli.identities.factor import freeze_factor_identity
    if not family_alias.isidentifier():raise ValueError('valid authored family name required')
    source = source_code if source_code is not None else f'''from tools.factors import FactorFamily
from alpha.factor import ColumnRef
from traderesearch_data.research.columns import ResearchColumn
class {family_alias}(FactorFamily):
    @staticmethod
    def factor_expr():
        return ColumnRef(ResearchColumn.from_manifest({selection.manifest()!r})).cs_ordinal_rank(ascending=False)
'''
    path = state / (family_alias+'.py')
    path.write_text(source)
    formula = factor_formula_identity(source_file=path, identity=family_alias+'|$F:1d',
                   object_kind='factor', blob_hash=hashlib.sha256(source.encode()).hexdigest())
    factor = freeze_factor_identity(owner_ref=selection.installation.owner, family_alias=family_alias,
        factor_alias=formula['canonical_identity'], family_formula_fingerprint=formula['family_formula_fingerprint'],
        self_formula_fingerprint=formula['self_formula_fingerprint'], params=formula['params'])
    factor.update(source_kind='transient', source_code=source.strip(), temporary=True, source_origin='test_inline')
    return {'_owner': selection.installation.owner, 'input_kind': 'research_columns',
            'factor_ref': factor['ref'], 'factors': [factor], 'run_id': 'observed-fund-acceptance',
            'workspace_id': 'isolated-research', 'output_requests': ['factor_series_values'],
            'run_spec': {'run_spec_version': 4, 'output_requests': ['factor_series_values'],
                         'analyses': ['factor_evaluation'], 'configuration': {'shared': {'factors': [factor]}}}}


def execute_local_fixture(payload, state, *, job_id):
    """Existing isolated direct-dispatch fixture, not an HTTP/auth/queue substitute."""
    import settings
    from server.jobs.models import JobRecord
    from server.jobs.states import JobStatus
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.dispatch.contract import DispatchMessage, RESEARCH_PROCESS_RUNNER_PATHS
    from server.jobs.dispatch.celery_app import execute_plan_payload, execute_dispatch_payload
    repository = JobRepository(settings.CACHE_DB_PATH)
    job = repository.create(JobRecord(job_id=job_id, run_id=payload['run_id'], owner=payload['_owner'],
        owner_issuer='urn:isolated-acceptance:identity-fixture', owner_subject='local-fixture-not-keycloak-validated',
        workspace_id=payload['workspace_id'], kind='factor_evaluation', status=JobStatus.SUBMITTED,
        deployment_id='isolated-fund-acceptance', service_port=8000, job_spec=payload,
        run_spec_hash=hashlib.sha256(json.dumps(payload['run_spec'], sort_keys=True).encode()).hexdigest(),
        runner_path=RESEARCH_PROCESS_RUNNER_PATHS['factor_evaluation']))
    message = DispatchMessage(job.job_id, 1, job.deployment_id, job.run_spec_hash, job.job_spec_hash, 8000)
    repository.claim_planning(job.job_id, 1)
    assert execute_plan_payload(message.to_dict(), repository=repository)['status'] == 'planned', repository.load(job.job_id).error
    status = execute_dispatch_payload(message.to_dict(), repository=repository)
    reopened = JobRepository(settings.CACHE_DB_PATH).load(job.job_id)
    assert status['status'] == 'succeeded', reopened.error
    return job,reopened


def run(handoff_path, state, *, start=None, end=None, require_benchmark_calendar=False):
    if state.exists():
        raise ValueError('fresh isolated state directory required; preserve previous receipts')
    state.mkdir(parents=True)
    # Redirect every application storage fallback before importing the Job stack.
    import settings
    from scripts import data_dir
    settings.CACHE_DB_PATH = state / 'jobs.sqlite'
    data_dir.CACHE_DB_PATH = settings.CACHE_DB_PATH
    from tools.data.sqlite.factor_source_store import _ensure_schema
    with sqlite3.connect(settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
    os.environ['GTHT_JOB_ARTIFACT_ROOT'] = str(state / 'artifacts')
    os.environ['TRADERESEARCH_SERVER_ID'] = 'isolated-fund-acceptance'
    handoff = json.loads(handoff_path.read_text())
    snapshot = Path(handoff['snapshot_root'])
    assert hashlib.sha256((snapshot / 'snapshot_receipt.json').read_bytes()).hexdigest() == handoff['source_receipt_sha256']
    from traderesearch_data.bundles import parse_bundle_manifest, bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.research.columns import ResearchColumn, read_column
    from sources import registry
    from sources.research import resolve
    bundle = parse_bundle_manifest(json.loads((snapshot / 'bundle.json').read_text()))
    installation = BundleInstallation('isolated-local-probe', 'mac-native-probe', 'fund-declared-probe',
                  bundle.bundle_id, bundle.version, bundle_content_fingerprint(bundle), 'acceptance-fixture')
    inventory = state / 'inventory' / 'fund'
    inventory.mkdir(parents=True)
    (inventory / 'bundle.json').write_bytes((snapshot / 'bundle.json').read_bytes())
    (inventory / 'research-installation.json').write_text(json.dumps(dict(
        installation=asdict(installation), snapshot_root=str(snapshot), reader_integration='fund_columns',
        snapshot_id=handoff['snapshot_id'], content_revision=handoff['content_revision'])))
    registry.BUNDLE_ROOT = inventory.parent
    registry.installed_bundles(refresh=True)
    from traderesearch_data.research.catalog import read_catalog
    identity_members=tuple(m.id for m in bundle.members if m.kind=='instrument_definitions')
    relation_members=tuple(m.id for m in bundle.members if m.kind=='historical_rules')
    catalog_selection=ResearchColumn(installation,identity_members[0],'catalog',handoff['snapshot_id'],handoff['content_revision'],
        tuple(p.product_ref for p in bundle.product_bindings if p.member_id==identity_members[0]),'observed_retrospective')
    catalog=read_catalog(bundle,installation,resolve(catalog_selection,owner=installation.owner)[1],
        snapshot_id=handoff['snapshot_id'],content_revision=handoff['content_revision'],identity_members=identity_members,relation_members=relation_members)
    now = datetime.now(timezone.utc).isoformat()
    version=handoff['handoff_version']
    if version not in {2,3}: raise ValueError('unsupported source handoff version')
    declarations=handoff['fields'] if version==2 else handoff['declared_columns']
    fields = []
    benchmark_dates = []
    for declaration in declarations:
        products = tuple(p.product_ref for p in bundle.product_bindings if p.member_id == declaration['member_id'])
        selection = ResearchColumn(installation, declaration['member_id'], declaration['column_key'],
                    handoff['snapshot_id'], handoff['content_revision'], products, 'observed_after_capture', now)
        loaded = read_column(*resolve(selection, owner=installation.owner), selection)
        assert len(loaded['rows']) == declaration['rows']
        assert loaded['selected_rows_sha256'] == declaration['selected_rows_sha256']
        if selection.member_id == 'benchmark':
            benchmark_dates = sorted({r['economic_date'] for r in loaded['rows'] if r['economic_date'] <= '2026-12-01'})
        fields.append({'member_id': selection.member_id, 'column_key': selection.column_key,
                       'rows': len(loaded['rows']), 'rows_sha256': loaded['selected_rows_sha256']})
    # Explicit current 25-ETF research group from the handed-off source policy.
    policy = json.loads((handoff_path.parents[5] / handoff['group_policy']).read_text())
    products = tuple(handoff['scope_products']) if version==3 else tuple('cn_public_fund_share:' + code for code in policy['share_codes'])
    start=start or handoff.get('window_start')
    end=end or handoff.get('as_of_economic_date')
    if not start or not end: raise ValueError('explicit source economic-date interval required')
    window=[day for day in benchmark_dates if start<=day<=end]
    selection = ResearchColumn(installation, 'nav', 'provider_daily_return_pct', handoff['snapshot_id'],
                handoff['content_revision'], products, 'observed_after_capture', now, start, end)
    covered = read_column(*resolve(selection, owner=installation.owner), selection)
    differences = {p: {'missing': sorted(set(window) - {r['economic_date'] for r in covered['rows'] if r['product_ref'] == p}),
                       'extra': sorted({r['economic_date'] for r in covered['rows'] if r['product_ref'] == p} - set(window))}
                   for p in products}
    calendar_matches=not any(d['missing'] or d['extra'] for d in differences.values())
    (state/'coverage.json').write_text(json.dumps({'benchmark_dates': window, 'by_product': differences,
        'benchmark_calendar_matches': calendar_matches, 'factor_only': not require_benchmark_calendar}, indent=2))
    if require_benchmark_calendar and not calendar_matches:
        raise ValueError('common benchmark-date source coverage incomplete; inspect coverage.json')
    payload = factor_payload(selection, state)
    job,reopened=execute_local_fixture(payload,state,job_id='fund-observed-rank')
    artifacts = [{'name': p.name, 'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                 for p in (state / 'artifacts').rglob('*') if p.is_file()]
    assert any(a['name'].endswith('.json') for a in artifacts)
    semantics = json.loads((snapshot / 'field_semantics.json').read_text())
    assert semantics['members']['cash']['cash_per_share']['unit'] == 'CNY_per_share'
    result = {'status': 'passed', 'observed_at_utc': now, 'snapshot_id': handoff['snapshot_id'],
              'economic_window': {'start': start, 'end': end}, 'benchmark_observation_dates': len(window),
              'benchmark_calendar_matches': calendar_matches, 'benchmark_comparison_qualified': False,
              'catalog': {'products': len(catalog['products']), 'parents': len(catalog['parent_relations']),
                          'parent_statuses': sorted({r['status'] for r in catalog['parent_relations']}),
                          'taxonomies': sorted({r['taxonomy_id'] for r in catalog['classifications']})},
              'six_fields': fields, 'cash_unit': 'CNY_per_share', 'cash_divided_by_ten': False,
              'job_id': job.job_id, 'job_spec_hash': job.job_spec_hash, 'result_summary': reopened.result_summary,
              'artifacts': artifacts, 'rabbitmq_used': False, 'keycloak_authenticated': False,
              'production_registered': False, 'orders': 0}
    (state / 'receipt.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps({k:v for k,v in result.items() if k != 'result_summary'}, ensure_ascii=False))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--handoff', required=True, type=Path)
    parser.add_argument('--state', required=True, type=Path)
    parser.add_argument('--start')
    parser.add_argument('--end')
    parser.add_argument('--require-benchmark-calendar', action='store_true')
    args = parser.parse_args()
    run(args.handoff.resolve(), args.state.resolve(), start=args.start, end=args.end, require_benchmark_calendar=args.require_benchmark_calendar)
