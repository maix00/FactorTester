"""Current node against recorded public Manager code, local positive RPC only.

The original authority/Job guards run; transport and Couch publication are local
fixtures. This is not live token/network or old native-library acceptance.
"""
from dataclasses import asdict,replace
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import types
import numpy as np
import pytest
from server.jobs.assurance import canonical_hash
from server.jobs.dispatch.remote import RemoteJobRepository
from server.jobs.models import JobRecord
from server.jobs.repository.sqlite import JobRepository
from server.jobs.states import JobStatus
from tests.server.test_execution_data_binding import _offer,_target,_requirement

PUBLIC='a69d6bbaa7bfc4893da8199578ce0772b06da23d'
ROOT=Path(__file__).resolve().parents[2]


@pytest.fixture(params=['recorded-public','current'])
def pair(request,tmp_path,monkeypatch):
    monkeypatch.setenv('GTHT_JOB_ARTIFACT_ROOT',str(tmp_path/'manager-artifacts'))
    repo=JobRepository(tmp_path/'manager.sqlite')
    if request.param=='recorded-public':
        name='server.jobs.dispatch._recorded_public_compat'
        module=types.ModuleType(name);module.__package__='server.jobs.dispatch';module.__file__=str(tmp_path/'recorded-public.py')
        monkeypatch.setitem(sys.modules,name,module)
        code=subprocess.check_output(['git','show',PUBLIC+':server/jobs/dispatch/node_service.py'],cwd=ROOT)
        exec(compile(code,module.__file__,'exec'),module.__dict__)
        service=module.ExecutionNodeService(repo,manager_id='remote-main')
    else:
        from server.jobs.dispatch.node_service import ExecutionNodeService
        service=ExecutionNodeService(repo,manager_id='remote-main')
    target=replace(_target(),manager_id='remote-main')
    offer=_offer();offer=replace(offer,installation=replace(offer.installation,authority='remote-main'))
    descriptor=dict(target=asdict(target),service_port=8000,offers=[asdict(offer)],runtime_adapters={offer.source_ref:dict(member_key='minute',adapter_id='native-v1',frequency='MIN1',instrument_scope='physical_contract',clock_policy='bar-end')},market_endpoint='')
    trace=[]
    class Client:
        def post_json(self,path,payload):
            trace.append(path)
            # JSON is the actual wire boundary; no Python object-sharing shortcut.
            payload=json.loads(json.dumps(payload))
            method={'/api/federation/execution/register':'register','/api/federation/execution/job':'operation','/api/federation/execution/result-file':'report_file','/api/federation/execution/report':'publish_report'}[path]
            return json.loads(json.dumps(getattr(service,method)(target.node_id,payload)))
    client=Client();client.service=service
    remote=RemoteJobRepository(client,descriptor);route=remote.register()
    binding=service.bind(target=descriptor['target'],requirements=[asdict(_requirement())],selections={_requirement().requirement_ref:offer.source_ref},test_type='backtest')
    job=repo.create(JobRecord(job_id='public-compat',run_id='public-compat',owner='fixture-owner',owner_issuer='https://fixture.invalid/realms/local',owner_subject='fixture-subject',workspace_id='compat',kind='backtest',status=JobStatus.SUBMITTED,deployment_id=route['route_id'],service_port=8000,job_spec={'run_spec':{'data_requirements':[asdict(_requirement())]},'execution_binding':binding},run_spec_hash=canonical_hash({'compat':True})))
    repo.claim_planning(job.job_id,1);remote.attempts[job.job_id]=1
    return repo,remote,job,tmp_path,trace


def test_native_json_plan_roundtrips_then_executes_in_node_rust(pair):
    repo,remote,job,_,_=pair
    from tools.factors.authoring import ColumnRef
    from tools.data.types import DataColumn
    from alpha.factor.compiler.spec import to_plan_spec
    from alpha import FactorPlanState
    expression=ColumnRef(DataColumn.CLOSE).rolling(2).mean()
    spec=to_plan_spec([expression],products=('P',))
    assert spec is not None
    saved=remote.set_execution_plan(job.job_id,plan={'kind':'nautilus_strategy_family','native_factor_plan':spec},notices=[],requires_confirmation=False)
    transferred=saved.execution_plan['native_factor_plan'];assert transferred==json.loads(json.dumps(spec))
    native=FactorPlanState(json.dumps(transferred),1)
    values=[float(np.asarray(native.update(np.array([v],dtype=float)))[0])for v in (2.,4.,8.)]
    assert np.isnan(values[0])and values[1:]==[3.,6.]
    assert repo.require(job.job_id).execution_plan_hash==saved.execution_plan_hash
    import pandas as pd
    from tools.data.types import DataFreq
    from tools.factors.adapters.alpha.expression import EvaluateContext
    from tools.factors.adapters.alpha.planning.batch import evaluate_alpha_batch_plan
    index=pd.date_range('2026-01-01',periods=3,freq='min')
    batch=evaluate_alpha_batch_plan([expression],EvaluateContext(['P'],DataFreq.MIN1,cache={},preloaded={('P',DataFreq.MIN1.name):pd.DataFrame({DataColumn.CLOSE.name:[2.,4.,8.]},index=index)}))
    np.testing.assert_allclose(batch[0].to_numpy().ravel(),values,equal_nan=True)


def test_plan_claim_heartbeat_progress_hash_upload_publish_and_terminal(pair,monkeypatch):
    repo,remote,job,root,trace=pair
    remote.set_execution_plan(job.job_id,plan={'kind':'nautilus_strategy_family'},notices=[],requires_confirmation=False)
    assert remote.claim_attempt(job.job_id,1).owner_subject=='fixture-subject'
    assert remote.heartbeat_attempt(job.job_id,1,'node-b')
    assert remote.record_progress(job.job_id,1,sequence=1,phase='replay',completed=1,total=1,percent=100)
    assert not remote.cancel_requested(job.job_id,1)
    folder=root/'node-output';folder.mkdir();path=folder/'result.json';path.write_bytes(b'{}'*140000)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    captured=[]
    def publish(**kw):
        assert kw['owner']=='fixture-owner'and kw['owner_subject']=='fixture-subject'
        kept=Path(kw['reports_dir'])/'result.json';assert hashlib.sha256(kept.read_bytes()).hexdigest()==digest
        captured.append(kw);return 'report:public-compat:1'
    monkeypatch.setattr('server.jobs.storage.couchdb_reports.publish_job_report',publish)
    assert remote.publish_report(job_id=job.job_id,reports_dir=folder)=='report:public-compat:1'
    assert len(captured)==1 and trace.count('/api/federation/execution/result-file')==2
    record=remote.transition(job.job_id,JobStatus.SUCCEEDED,result_summary={'report_ref':'report:public-compat:1'})
    assert record.status==JobStatus.SUCCEEDED and record.owner_subject=='fixture-subject'
    artifact=repo.list_artifacts(job_id=job.job_id,owner=job.owner)[0]
    assert artifact['content_hash']==digest and artifact['size_bytes']==path.stat().st_size



def test_recorded_advanced_rpc_gap_is_explicit_not_silently_downgraded():
    old=subprocess.check_output(['git','show',PUBLIC+':server/jobs/dispatch/node_service.py'],cwd=ROOT,text=True)
    current=(ROOT/'server/jobs/dispatch/node_service.py').read_text()
    assert 'action == "adjustment_inputs"'not in old
    assert 'action == "adjustment_inputs"'in current
    assert 'common Bar adapter' in old
    assert 'common Bar semantics and frequency' in current


@pytest.mark.parametrize('pair',['current'],indirect=True)
def test_current_extension_preserves_frozen_adjustment_request(pair,monkeypatch):
    repo,remote,job,_,_=pair;seen=[]
    def read(state,*,record,request):
        assert state.server_id=='remote-main'
        assert record.owner_subject=='fixture-subject' and record.job_id==job.job_id
        seen.append(request);return {'rows':[],'source_ref':'fixture-approved-input','clock_policy':'previous-session'}
    monkeypatch.setattr('server.manager.services.execution_adjustments.read_bound_adjustment_inputs',read)
    result=remote.read_adjustment_inputs(job,column_ref={'ref':'fixture-frozen-column'},contract_uids=['CFFEX|F|T|2403'],start_date='2024-01-01',end_date='2024-01-02',max_rows=8)
    assert result['source_ref']=='fixture-approved-input'and seen[0]['max_rows']==8


@pytest.mark.parametrize('pair',['current'],indirect=True)
def test_current_binding_preserves_multiple_explicit_source_members(pair):
    _,remote,_,_,_=pair
    from traderesearch_data.execution import offer_from_dict
    first=offer_from_dict(remote.descriptor['offers'][0]);second=replace(first,member_id='minute-alt',product_ref='TL.CFE')
    remote.descriptor['offers'].append(asdict(second))
    remote.descriptor['runtime_adapters'][second.source_ref]={**remote.descriptor['runtime_adapters'][first.source_ref],'member_key':'minute-alt','adapter_id':'native-alternate'}
    remote.register()
    requirements=(_requirement(),replace(_requirement(),product_ref='TL.CFE'))
    binding=remote.client.service.bind(target=remote.descriptor['target'],requirements=[asdict(r)for r in requirements],selections={r.requirement_ref:o.source_ref for r,o in zip(requirements,(first,second),strict=True)},test_type='backtest')
    assert [item['source_ref']for item in binding['inputs']]==[first.source_ref,second.source_ref]
    assert [item['runtime_adapter']['member_key']for item in binding['inputs']]==['minute','minute-alt']
