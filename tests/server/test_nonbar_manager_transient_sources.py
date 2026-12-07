"""Normal source freeze contract for an owned, explicitly uploaded non-Bar factor."""
import json
import pytest
from tests.server.test_research_column_jobs import setup_source,frozen_payload
from tests.server.test_research_job_lifecycle import client,_create_workspace,_update
from server.modules.research import research_jobs


def configured_request(client,tmp_path,monkeypatch):
    selection=setup_source(tmp_path,monkeypatch,owner='alice')
    payload=frozen_payload(tmp_path,selection)
    workspace=_create_workspace(client)
    from server.services.research_configurations import SCHEMA_VERSION
    configuration={'schema_version':SCHEMA_VERSION,'shared':{'factors':payload['factors']},
        'analyses':{'factor_evaluation':{'execution':{'settings':{'input_kind':'research_columns','factor_ref':payload['factor_ref']}}}},'ui':{}}
    _update(client,workspace,configuration)
    return {'workspace_id':workspace['workspace_id'],'configuration_revision':workspace['configuration']['revision'],
        'analyses':['factor_evaluation'],'output_requests':['factor_series_values']},payload


def test_explicit_transient_upload_can_freeze_normal_manager_context(client,tmp_path,monkeypatch):
    request,payload=configured_request(client,tmp_path,monkeypatch)
    factor=payload['factors'][0]
    request['transient_factor_sources']=[{'path':'custom_factors/ObservedRank.py','source_code':factor['source_code']}]
    collected=[]
    context=research_jobs.prepare_manager_run_context(request,owner='alice',source_free=True,
        storage_server_id='isolated-manager',source_collector=collected.extend)
    assert context['prepared']['portable_factor_sources'][0]['source_sha256']
    assert 'source_code' not in context['prepared']['portable_factor_sources'][0]
    assert collected[0]['source_code']==factor['source_code']
    json.dumps(context)

    from types import SimpleNamespace
    from server.manager.http.service_selection import ServiceSelectionRoutesMixin
    from server.manager.services.test_authoring import TestAuthoringService
    from server.manager.domain.federation import ServiceRoute
    from server.services.research_run_context import load_manager_run_context,MANAGER_RUN_CONTEXT_KEY
    class Harness(ServiceSelectionRoutesMixin):
        state=SimpleNamespace(server_id='isolated-manager',test_authoring=TestAuthoringService())
    harness=Harness()
    body=harness._prepare_manager_run_context(json.dumps(request).encode(),principal='alice')
    local=ServiceRoute(server_id='isolated-manager',role='feat',branch='isolated',revision='test',port=8000)
    local_body=harness._run_body_for_route(body,local,'alice')
    assert json.loads(local_body)[MANAGER_RUN_CONTEXT_KEY]['prepared']['transient_sources'][0]['source_code']==factor['source_code']
    loaded=load_manager_run_context(json.loads(local_body)[MANAGER_RUN_CONTEXT_KEY],owner='alice')
    assert loaded['transient_sources'][0]['source_code']==factor['source_code']
    from tests.server.test_research_column_jobs import _REAL_CAPABILITY_PLANS
    monkeypatch.setattr(research_jobs,'_capability_plans',_REAL_CAPABILITY_PLANS)
    preview=client.post('/api/runs/capability-preview',json=json.loads(local_body))
    assert preview.status_code==200,preview.get_json()
    submitted=client.post('/api/runs',json=json.loads(local_body))
    assert submitted.status_code==202,submitted.get_json()
    assert submitted.get_json()['jobs'][0]['job_id']
    remote=ServiceRoute(server_id='remote',role='main',branch='main',revision='test',port=8000,
        peer_control_endpoint='https://example.invalid',proxy_token='unit-fixture-not-a-credential')
    remote_body=harness._run_body_for_route(body,remote,'alice')
    assert remote_body==body
    assert 'transient_factor_sources' not in json.loads(remote_body)
    remote_context=json.loads(remote_body)[MANAGER_RUN_CONTEXT_KEY]
    assert remote_context['prepared']['transient_sources']==[]
    assert all('source_code' not in entry for entry in remote_context['prepared']['portable_factor_sources'])
    assert remote_context['prepared']['run_spec']==json.loads(local_body)[MANAGER_RUN_CONTEXT_KEY]['prepared']['run_spec']


def test_missing_unuploaded_source_is_a_typed_normal_authoring_error(client,tmp_path,monkeypatch):
    from server.manager.services.test_authoring import TestAuthoringService,TestAuthoringError
    request,payload=configured_request(client,tmp_path,monkeypatch)
    with pytest.raises(TestAuthoringError) as error:
        TestAuthoringService.prepare_run_context(request,owner='alice')
    assert error.value.status==400 and error.value.details['code']=='factor_source_unavailable'
