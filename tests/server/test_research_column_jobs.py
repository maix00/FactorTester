"""Formal factor_evaluation planner/worker path with non-Bar source inputs."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sys

import pytest
from tools.factors.alias_validator import factor_formula_identity
from tools.cli.identities.factor import freeze_factor_identity
from tests.server.test_research_columns import fixture


def setup_source(tmp_path, monkeypatch, owner="owner"):
    from sources import registry
    from traderesearch_data.bundles import parse_bundle_manifest, bundle_content_fingerprint
    from dataclasses import replace
    bundle, selection, rows, _ = fixture()
    raw = json.loads(json.dumps(asdict(bundle)))
    raw['schema_version'] = 2
    raw.pop('labels')
    for member in raw['members']:
        member.pop('labels')
        member['integrations'] = {'research_columns': 'tr443_fixture_reader:open_snapshot'}
        for column in member['data_columns']:
            column.pop('labels')
    root = tmp_path / 'inventory'
    folder = root / 'fixture'
    folder.mkdir(parents=True)
    (folder / 'bundle.json').write_text(json.dumps(raw))
    bundle = parse_bundle_manifest(raw)
    selection = replace(selection, installation=replace(selection.installation,
                         bundle_fingerprint=bundle_content_fingerprint(bundle), owner=owner))
    (folder / 'research-installation.json').write_text(json.dumps(dict(
        installation=asdict(selection.installation), snapshot_id='snapshot', content_revision='revision',
        snapshot_root=str(folder), reader_integration='research_columns')))
    (folder / 'rows.json').write_text(json.dumps(rows))
    (tmp_path / 'tr443_fixture_reader.py').write_text('''
import json
from pathlib import Path
from traderesearch_data.research.columns import digest
class Reader:
    def __init__(self, root): self.root = root
    def read(self, member_id, **kwargs):
        rows = json.loads((Path(self.root)/'rows.json').read_text())
        return {'rows':rows,'read_receipt':dict(member_id=member_id,**kwargs,snapshot_id='snapshot',content_revision='revision',rows=len(rows),normalized_rows_sha256=digest(rows))}
def open_snapshot(root): return Reader(root)
''')
    monkeypatch.syspath_prepend(str(tmp_path))
    sys.modules.pop('tr443_fixture_reader', None)
    monkeypatch.setattr(registry, 'BUNDLE_ROOT', root)
    monkeypatch.setattr(registry, '_INVENTORY', None)
    monkeypatch.setattr(registry, '_MODULES', ())
    return selection


def frozen_payload(tmp_path, selection):
    # A real ordinary frozen factor definition, not a hardcoded runner operation.
    source = f'''from tools.factors import FactorFamily
from alpha.factor import ColumnRef
from traderesearch_data.research.columns import ResearchColumn
class ObservedRank(FactorFamily):
    @staticmethod
    def factor_expr():
        return ColumnRef(ResearchColumn.from_manifest({selection.manifest()!r})).cs_ordinal_rank(ascending=False)
'''
    path = tmp_path / 'ObservedRank.py'
    path.write_text(source)
    formula = factor_formula_identity(source_file=path, identity='ObservedRank|$F:1d',
                                      object_kind='factor', blob_hash=hashlib.sha256(source.encode()).hexdigest())
    factor = freeze_factor_identity(owner_ref=selection.installation.owner, family_alias='ObservedRank',
                                    factor_alias=formula['canonical_identity'],
                                    family_formula_fingerprint=formula['family_formula_fingerprint'],
                                    self_formula_fingerprint=formula['self_formula_fingerprint'], params=formula['params'])
    factor.update(source_kind='transient', source_code=source.strip(), temporary=True, source_origin='test_inline')
    return {'_owner': selection.installation.owner, 'input_kind': 'research_columns', 'factor_ref': factor['ref'],
            'factors': [factor], 'run_id': 'run-research', 'workspace_id': 'research',
            'output_requests': ['factor_series_values'],
            'run_spec': {'run_spec_version': 4, 'configuration': {'shared': {'factors': [factor]}}}}


def test_formal_plan_and_runner_use_frozen_alpha_factor(tmp_path, monkeypatch):
    from server.jobs.planning.research_execution import build_execution_plan
    from server.jobs.factor_analysis.research_columns import run_columns
    selection = setup_source(tmp_path, monkeypatch)
    payload = frozen_payload(tmp_path, selection)
    plan = build_execution_plan('factor_evaluation', payload)
    assert plan['resolved']['input_kind'] == 'research_columns'
    result = run_columns(payload, include_series=True)
    assert result['orders'] == 0
    assert result['finite_values'] == 5
    assert result['factor_series']['series'][0]['values'] == [2., 2.]
    assert not result['historical_availability_claimed']


def test_research_parameter_roundtrip_preserves_source_and_factor_composition(tmp_path, monkeypatch):
    from tools.parameters.DataColumnParam import DataColumnParam, data_column_parameter_manifest, _normalize_data_column_parameter
    from alpha.factor import ColumnRef
    selection = setup_source(tmp_path, monkeypatch)
    expression = ColumnRef(selection)
    restored = _normalize_data_column_parameter(data_column_parameter_manifest(expression))
    assert restored._structural_key() == expression._structural_key()
    direct = data_column_parameter_manifest(selection)
    assert _normalize_data_column_parameter(json.loads(json.dumps(direct))).column == selection
    parameter = DataColumnParam('SourceNAVColumn443', default_value=selection)
    assert parameter.default_value.column == selection


def test_installation_listing_is_owner_scoped_and_source_free(tmp_path, monkeypatch):
    from sources.research import offers, resolve
    selection = setup_source(tmp_path, monkeypatch)
    assert offers('another-owner') == []
    with pytest.raises(PermissionError):
        resolve(selection, owner='another-owner')
    monkeypatch.setattr('sources.research.importlib.import_module', lambda *a: pytest.fail('listing executed source'))
    assert offers('owner')[0]['members'][0]['columns'][0]['key'] == 'nav'


def test_formal_worker_persists_and_reopens_result_artifacts(tmp_path, monkeypatch):
    from server.jobs.dispatch.celery_app import execute_dispatch_payload, execute_plan_payload
    from server.jobs.dispatch.contract import DispatchMessage, RESEARCH_PROCESS_RUNNER_PATHS
    from server.jobs.dispatch.executors import ProcessRunnerExecutor
    from server.jobs.dispatch.research_runners import run_factor_evaluation
    from server.jobs.models import JobRecord
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.states import JobStatus
    selection = setup_source(tmp_path, monkeypatch)
    payload = frozen_payload(tmp_path, selection)
    monkeypatch.setenv('GTHT_JOB_ARTIFACT_ROOT', str(tmp_path / 'artifacts'))
    repository = JobRepository(tmp_path / 'jobs.sqlite')
    job = repository.create(JobRecord(job_id='observed-factor-job', run_id='run-research', owner='owner',
        owner_issuer='urn:isolated-test:identity-fixture', owner_subject='test-owner', workspace_id='research',
        kind='factor_evaluation', status=JobStatus.SUBMITTED, deployment_id='isolated', service_port=8000,
        job_spec=payload, run_spec_hash='a'*64, runner_path=RESEARCH_PROCESS_RUNNER_PATHS['factor_evaluation']))
    message = DispatchMessage(job.job_id, 1, 'isolated', job.run_spec_hash, job.job_spec_hash, 8000)
    repository.claim_planning(job.job_id, 1)
    planned = execute_plan_payload(message.to_dict(), repository=repository)
    assert planned['status'] == 'planned', repository.load(job.job_id).error
    result = execute_dispatch_payload(message.to_dict(), repository=repository,
               executor=ProcessRunnerExecutor({'factor_evaluation': run_factor_evaluation}))
    record = JobRepository(tmp_path / 'jobs.sqlite').load(job.job_id)
    assert result['status'] == 'succeeded', record.error
    assert record.result_summary['finite_values'] == 5
    artifacts = list((tmp_path / 'artifacts').rglob('*.json'))
    payloads = [json.loads(path.read_text()) for path in artifacts]
    series = [p for p in payloads if 'series' in p]
    assert series and len(series[0]['series']) == 3
    assert execute_dispatch_payload(message.to_dict(), repository=repository,
               executor=ProcessRunnerExecutor({'factor_evaluation': run_factor_evaluation}))['status'] == 'duplicate'


# Reuse the established HTTP principal/configuration fixture; the actual planner
# is restored below so the non-Bar branch is not satisfied by its planner stub.
from tests.server.test_research_job_lifecycle import client, _create_workspace, _update
from server.modules.research import research_jobs
_REAL_CAPABILITY_PLANS = research_jobs._capability_plans


def test_existing_run_api_submits_non_bar_without_trial_plan(client, tmp_path, monkeypatch):
    selection = setup_source(tmp_path, monkeypatch, owner="alice")
    payload = frozen_payload(tmp_path, selection)
    workspace = _create_workspace(client)
    from server.services.research_configurations import SCHEMA_VERSION
    configuration = {"schema_version": SCHEMA_VERSION, "shared": {"factors": payload['factors']},
                     "analyses": {"factor_evaluation": {"execution": {"settings": {
                         "input_kind": "research_columns", "factor_ref": payload['factor_ref']}}}}, "ui": {}}
    _update(client, workspace, configuration)
    monkeypatch.setattr(research_jobs, '_capability_plans', _REAL_CAPABILITY_PLANS)
    response = client.post('/api/runs', json={
        'workspace_id': workspace['workspace_id'],
        'configuration_revision': workspace['configuration']['revision'],
        'analyses': ['factor_evaluation'], 'output_requests': ['factor_series_values']})
    assert response.status_code == 202, response.get_json()
    job_id = response.get_json()['jobs'][0]['job_id']
    from server.jobs.repository.sqlite import JobRepository
    job = JobRepository().require(job_id, owner='alice')
    assert job.job_spec['input_kind'] == 'research_columns'
    assert job.job_spec['execution_plan']['resolved']['research_columns'][0]['snapshot_id'] == 'snapshot'
    assert 'trial_plan_hash' not in job.job_spec
    listing = client.get('/api/test-authoring/research-column-sources')
    assert listing.status_code == 200
    assert listing.get_json()['sources'][0]['installation']['owner'] == 'alice'
    assert 'snapshot_root' not in listing.get_data(as_text=True)


def test_plan_hash_freezes_source_unit_semantics(tmp_path, monkeypatch):
    from server.jobs.planning.research_execution import build_execution_plan, verify_execution_plan
    selection = setup_source(tmp_path, monkeypatch)
    payload = frozen_payload(tmp_path, selection)
    definition = {'semantics_version': '1', 'definition': {'unit': 'CNY_per_share'}}
    monkeypatch.setattr('sources.research.describe_column', lambda *args, **kwargs: definition)
    payload['execution_plan'] = build_execution_plan('factor_evaluation', payload)
    definition['definition']['unit'] = 'CNY_per_10_shares'
    with pytest.raises(RuntimeError, match='changed after planning'):
        verify_execution_plan('factor_evaluation', payload)
