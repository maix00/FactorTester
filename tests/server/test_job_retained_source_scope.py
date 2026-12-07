"""Real retained-input hydration through unit transport; no service/auth claim."""
import base64
import hashlib
from threading import Event
from types import SimpleNamespace

import pytest

from server.jobs.dispatch.remote import RemoteJobRepository
from server.jobs.dispatch.retained_sources import repository_source_scope
from server.jobs.dispatch.research_runners import _factor_runtime_scope
from server.jobs.planning.runners import plan_job
from server.services.factor_registry import resolve_active_run_factor_source, run_factor_source_policy_scope

OWNER = 'owner-a'
FAMILY = 'RetainedMean'
SOURCE = 'class RetainedMean: pass\n'


def inputs(tmp_path, monkeypatch, *, corrupt=False):
    monkeypatch.setenv('GTHT_JOB_ARTIFACT_ROOT', str(tmp_path / 'artifacts'))
    digest = hashlib.sha256(SOURCE.encode()).hexdigest()
    manifest = {'canonical_family_ref': f'{OWNER}:{FAMILY}', 'factor_id': FAMILY,
                'path': 'manager_factor_sources/mean.py', 'source_kind': 'custom',
                'source_owner': OWNER, 'source_access_policy': 'transient_run_source'}
    spec = {'run_spec': {'factor_source_policy': {'mode': 'transient_run_source', 'files': [manifest]},
                        'configuration': {'shared': {'factors': []}}}}
    record = SimpleNamespace(job_id='owned-job', attempt=1, owner=OWNER,
                             kind='backtest', job_spec=spec)
    repo = RemoteJobRepository(None, {})
    calls = []

    def rpc(operation, job_id, **kwargs):
        assert job_id == record.job_id
        calls.append(operation)
        if operation == 'input_manifest':
            return {'files': [{'name': 'factor_source__RetainedMean', 'artifact_role': 'input',
                              'artifact_kind': 'factor_source', 'state': 'active',
                              'logical_path': manifest['path'], 'size_bytes': len(SOURCE),
                              'content_hash': digest}]}
        assert operation == 'input_block' and kwargs['offset'] == 0
        content = SOURCE.replace('pass', 'fail') if corrupt else SOURCE
        return {'data': base64.b64encode(content.encode()).decode()}

    repo._rpc = rpc
    payload = {**spec, '_owner': OWNER, 'job_id': record.job_id, 'attempt': record.attempt,
               'kind': 'backtest', 'runner_path': 'normal:runner', 'job_spec': spec}
    return repo, record, payload, calls


def active_source():
    value = resolve_active_run_factor_source('custom', OWNER, FAMILY)
    assert value['source_code'] == SOURCE and value['run_scoped']


def test_verified_remote_sources_survive_actual_planner_and_process_scopes(tmp_path, monkeypatch):
    repo, record, payload, calls = inputs(tmp_path, monkeypatch)
    from server.jobs.planning import research_execution

    def build(_kind, _spec):
        with run_factor_source_policy_scope(record.job_spec['run_spec'], owner=OWNER):
            active_source()
        return {'kind': 'validated-input'}

    monkeypatch.setattr(research_execution, 'build_execution_plan', build)
    plans = []
    with repository_source_scope(repo, record):
        plan_job(payload, SimpleNamespace(emit_plan=plans.append), Event())
        with _factor_runtime_scope(payload):
            active_source()
        active_source()
    assert plans[0]['plan'] == {'kind': 'validated-input'}
    assert calls == ['input_manifest', 'input_block']
    assert repo.input_manifests == {}
    assert not (tmp_path / 'artifacts/owned-job/inputs-1').exists()
    assert resolve_active_run_factor_source('custom', OWNER, FAMILY) is None


@pytest.mark.parametrize('change', [
    {'job_id': 'different-job'}, {'attempt': 2}, {'_owner': 'different-owner'},
    {'attempt': True}, {'attempt': None},
])
def test_verified_sources_do_not_cross_job_attempt_or_owner(tmp_path, monkeypatch, change):
    repo, record, payload, _ = inputs(tmp_path, monkeypatch)
    with repository_source_scope(repo, record):
        with pytest.raises(ValueError, match='retained factor source is unavailable'):
            with _factor_runtime_scope({**payload, **change}):
                active_source()
        active_source()


def test_serialized_flag_cannot_assert_a_verified_source_scope(tmp_path, monkeypatch):
    _repo, _record, payload, _ = inputs(tmp_path, monkeypatch)
    payload['verified_retained_source_attempt'] = [payload['job_id'], 1, OWNER]
    with pytest.raises(ValueError, match='retained factor source is unavailable'):
        with _factor_runtime_scope(payload):
            active_source()


def test_hash_failure_never_activates_scope_and_removes_staging(tmp_path, monkeypatch):
    repo, record, _payload, _ = inputs(tmp_path, monkeypatch, corrupt=True)
    with pytest.raises(ValueError, match='retained input hash mismatch'):
        with repository_source_scope(repo, record):
            pytest.fail('corrupt retained source reached execution')
    assert not (tmp_path / 'artifacts/owned-job/inputs-1').exists()
    assert resolve_active_run_factor_source('custom', OWNER, FAMILY) is None


def test_scope_restores_after_runner_exception(tmp_path, monkeypatch):
    repo, record, payload, _ = inputs(tmp_path, monkeypatch)
    with pytest.raises(RuntimeError, match='runner failed'):
        with repository_source_scope(repo, record), _factor_runtime_scope(payload):
            active_source()
            raise RuntimeError('runner failed')
    assert resolve_active_run_factor_source('custom', OWNER, FAMILY) is None


def test_planning_boundary_supplies_the_durable_attempt_identity(tmp_path, monkeypatch):
    from tests.server.test_job_dispatch_planning import _job
    from server.jobs.dispatch.celery_app import execute_plan_payload
    from server.jobs.dispatch.contract import DispatchMessage

    repository = _job(tmp_path, monkeypatch)
    record = repository.claim_planning('plan-job', 1)
    message = DispatchMessage(record.job_id, record.attempt, record.deployment_id,
                              record.run_spec_hash, record.job_spec_hash, record.service_port)

    def planner(payload, sink, _cancel):
        assert (payload['job_id'], payload['attempt'], payload['_owner']) == (
            record.job_id, record.attempt, record.owner,
        )
        sink.emit_plan({'plan': {'kind': 'identity-bound'}})

    assert execute_plan_payload(message.to_dict(), repository=repository, planner=planner)['status'] == 'planned'
