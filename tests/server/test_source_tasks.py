"""Normal API -> real worker heartbeat/default executor -> evidence/idempotency."""
from datetime import datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path
import sys
import pytest
from flask import Flask


@pytest.fixture
def installed(tmp_path,monkeypatch):
    import settings
    from sources import registry
    from tests.benchmarks.managed_job_source import install
    from server.jobs.repository.sqlite import JobRepository
    monkeypatch.setattr(settings,'CACHE_DB_PATH',tmp_path/'jobs.sqlite')
    monkeypatch.setattr(settings,'CACHE_DIR',tmp_path/'cache')
    monkeypatch.setattr(registry,'BUNDLE_ROOT',tmp_path/'inventory');monkeypatch.setattr(registry,'_INVENTORY',None)
    monkeypatch.syspath_prepend(str(tmp_path))
    for key,value in {'FACTORTESTER_BROKER_URL':'memory://','FACTORTESTER_JOB_DB':str(tmp_path/'jobs.sqlite'),'FACTORTESTER_DEPLOYMENT_ID':'source-worker','FACTORTESTER_SERVICE_PORT':'8000',
        'GTHT_JOB_ARTIFACT_ROOT':str(tmp_path/'artifacts'),'TR_MANAGER_ENDPOINT':'','TRADERESEARCH_COUCHDB_AUTHORITY':'0',
        'TRADERESEARCH_CONTROL_DATABASE_URL':'','FACTORTESTER_CONTROL_DATABASE_URL':''}.items():monkeypatch.setenv(key,value)
    selection=install(tmp_path,'fixture-user')
    script=tmp_path/'project.py';script.write_text("import argparse,json\nfrom pathlib import Path\np=argparse.ArgumentParser();p.add_argument('--as-of');p.add_argument('--output');a=p.parse_args();o=Path(a.output);o.mkdir(exist_ok=True,parents=True);(o/'snapshot.json').write_text(json.dumps({'analysis_business_date':a.as_of,'current_peer_rows':2,'current_status_counts':{'watch':2},'formal_predictive_acceptance':False}))\n")
    config_path=tmp_path/'inventory/synthetic/research-installation.json';config=json.loads(config_path.read_bytes())
    config['tasks']={'projection':{'label':'Owned source projection','cwd':str(tmp_path),'argv':[sys.executable,'-B',str(script),'--as-of','{as_of}','--output','{output}'],
        'parameters':{},'inputs':{str(script):hashlib.sha256(script.read_bytes()).hexdigest()},'outputs':{'result':'snapshot.json'},
        'timezone':'Asia/Taipei','timeout_seconds':10,'simulation_flag':'','omit_result_keys':[]}}
    config_path.write_text(json.dumps(config))
    from server.jobs.dispatch.worker_app import heartbeat_target_once
    assert heartbeat_target_once(deployment='source-worker',service_port=8000)
    return tmp_path,JobRepository()


def test_normal_authorized_api_uses_default_worker_and_existing_plan_loop(installed,monkeypatch):
    root,repo=installed
    from server.jobs.source_tasks.api import dispatch,BASE
    from server.identity.request_context import identity_request,bind_verified_identity
    from server.manager.services.test_authoring import TestAuthoringService
    identity={'username':'fixture-user','keycloak_subject':'fixture-subject','keycloak_issuer':'https://fixture.invalid/realms/local'}
    with identity_request():
        bind_verified_identity('fixture-verified-token',identity)
        service=TestAuthoringService()
        tasks=service.get(BASE,owner='fixture-user').payload['tasks']
        assert len(tasks)==1 and 'argv'not in json.dumps(tasks) and str(root)not in json.dumps(tasks)
        request={'task_ref':tasks[0]['task_ref'],'as_of':datetime.now(timezone.utc).astimezone(__import__('zoneinfo').ZoneInfo('Asia/Taipei')).date().isoformat()}
        first=service.write('POST',BASE+'/runs',owner='fixture-user',payload=request)
        second=service.write('POST',BASE+'/runs',owner='fixture-user',payload=request)
        assert first.status==202 and second.payload['reused'] and first.payload['job_id']==second.payload['job_id']
        service.write('POST',BASE+'/schedules',owner='fixture-user',payload={'task_ref':tasks[0]['task_ref'],'at_time':'00:00'})
        from server.jobs.source_tasks.schedules import due_once
        assert due_once(repo)['reused']==1
    from server.jobs.dispatch.contract import DispatchMessage
    from server.jobs.dispatch.celery_app import execute_plan_payload,execute_dispatch_payload
    job=repo.require(first.payload['job_id'],owner='fixture-user');assert job.deployment_id=='source-worker'
    assert (job.owner_issuer,job.owner_subject)==(identity['keycloak_issuer'],identity['keycloak_subject'])
    message=DispatchMessage(job.job_id,1,job.deployment_id,job.run_spec_hash,job.job_spec_hash,8000)
    repo.claim_planning(job.job_id,1);assert execute_plan_payload(message.to_dict(),repository=repo)['status']=='planned'
    # No injected executor: this is the registered normal executor path.
    assert execute_dispatch_payload(message.to_dict(),repository=repo)['status']=='succeeded'
    reopened=repo.require(job.job_id,owner=job.owner);assert reopened.result_summary['current_peer_rows']==2
    artifact=next(a for a in repo.list_artifacts(job_id=job.job_id,owner=job.owner)if a['name']=='result')
    data=root/'artifacts'/artifact['relative_path'];assert hashlib.sha256(data.read_bytes()).hexdigest()==artifact['content_hash']
    assert json.loads(data.read_bytes())['formal_predictive_acceptance']is False


def test_daily_mandate_pauses_and_follows_accepted_same_installation_revision(installed):
    root,repo=installed
    from server.jobs.source_tasks.registry import offers
    from server.jobs.source_tasks.schedules import put,due_once,listing
    from server.jobs.dispatch.worker_app import heartbeat_target_once
    identity={'owner':'fixture-user','issuer':'https://fixture.invalid/realms/local','subject':'fixture-subject'}
    offer=offers('fixture-user')[0]
    now=datetime.now(timezone.utc)
    put(repo,identity,{'task_ref':offer['task_ref'],'at_time':'00:00','enabled':True})
    assert due_once(repo,now)['submitted']==1
    assert due_once(repo,now+timedelta(seconds=61))['reused']==1
    put(repo,identity,{'task_ref':offer['task_ref'],'at_time':'00:00','enabled':False})
    assert due_once(repo,now+timedelta(seconds=122))['submitted']==0
    assert not listing(repo,identity)[0]['enabled']
    # Source owner's accepted private definition update, not a browser argv.
    config=root/'inventory/synthetic/research-installation.json';value=json.loads(config.read_bytes())
    value['tasks']['projection']['label']='Accepted next source revision';config.write_text(json.dumps(value))
    assert heartbeat_target_once(deployment='source-worker',service_port=8000)
    next_offer=offers('fixture-user')[0];assert next_offer['task_ref']!=offer['task_ref']
    put(repo,identity,{'task_ref':next_offer['task_ref'],'at_time':'00:00','enabled':True})
    assert due_once(repo,now+timedelta(seconds=183))['submitted']==1


def test_manager_http_registers_source_task_routes_with_verified_session(installed,monkeypatch):
    root,repo=installed
    from tests.scripts.test_worktree_manager_client_app import authenticated_state,running_manager
    from urllib.request import Request,urlopen
    state=authenticated_state(root/'manager')
    state.session=lambda token: {'username':'fixture-user','role':'user','alias':'fixture-user',
        'keycloak_subject':'fixture-subject','keycloak_issuer':'https://fixture.invalid/realms/local','keycloak_roles':[]}if token=='user-token'else None
    from server.jobs.source_tasks.api import BASE
    with running_manager(state)as base:
        with urlopen(Request(base+BASE,headers={'Authorization':'Bearer user-token'}))as response:
            value=json.loads(response.read())
        assert len(value['tasks'])==1
        body=json.dumps({'task_ref':value['tasks'][0]['task_ref'],'as_of':datetime.now(__import__('zoneinfo').ZoneInfo('Asia/Taipei')).date().isoformat()}).encode()
        with urlopen(Request(base+BASE+'/runs',data=body,headers={'Authorization':'Bearer user-token','Content-Type':'application/json'}))as response:
            assert response.status==202
            job=json.loads(response.read())
        assert repo.require(job['job_id'],owner='fixture-user').owner_subject=='fixture-subject'


def test_owned_mandate_can_stop_when_source_worker_is_offline(installed,monkeypatch):
    _,repo=installed
    from server.jobs.source_tasks.registry import offers
    from server.jobs.source_tasks.schedules import put,due_once,listing
    from server.jobs.source_tasks import service
    identity={'owner':'fixture-user','issuer':'https://fixture.invalid/realms/local','subject':'fixture-subject'}
    key=put(repo,identity,{'task_ref':offers('fixture-user')[0]['task_ref'],'at_time':'00:00'})
    monkeypatch.setattr(service,'targets',lambda *_:[])
    # Same source selector cannot silently choose another installation.
    monkeypatch.setattr('server.jobs.source_tasks.schedules.targets',lambda *_:[])
    assert due_once(repo)['waiting']==1
    assert put(repo,identity,{'schedule_id':key,'enabled':False})==key
    assert listing(repo,identity)[0]['enabled']==0
