"""Existing generic local Job executes a pinned source-owned offline projection.

Explicit fixture mapping only: not registered in Manager/default worker. No
scheduler, authentication change, source update, price calculation or network.
"""
import argparse
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
from tests.benchmarks.fund_snapshot_fixture import export_reader
from tests.benchmarks.verify_fund_fee_snapshot import configure,sha

SOURCE_MODULES=('src/__init__.py','src/core/__init__.py','src/core/registry/__init__.py','src/core/registry/research.py',
 'src/fund_selection/__init__.py','src/fund_selection/screening/__init__.py','src/fund_selection/screening/closeout.py',
 'src/fund_selection/prospective/monitor.py','src/scrape/__init__.py',
 'src/scrape/fund_data/__init__.py','src/scrape/fund_data/bundle/__init__.py','src/scrape/fund_data/bundle/adapter.py')
SOURCE_REVISION='104de0fd37f4c6c1561c6fb6188bc5376ccf69ca'


def source_command(spec,output):
    root=Path(spec['source_checkout'])
    if (root/'src/fund_selection/prospective/__init__.py').exists():raise ValueError('pinned namespace gained an initializer')
    for name,digest in spec['source_code_sha256'].items():
        if sha(root/name)!=digest:raise ValueError('source command code changed')
    for name,digest in spec['candidate_input_sha256'].items():
        if sha(name)!=digest:raise ValueError('frozen candidate input changed')
    if sha(root/'docs/fund_selection/plans/screening/closeout_monitor_v1.json')!=spec['contract_sha256']:raise ValueError('source contract changed')
    # Normal source entrypoint, with an audit hook bounding this offline fixture.
    code="import sys,runpy;sys.addaudithook(lambda event,args: (_ for _ in ()).throw(RuntimeError('offline only')) if event=='socket.connect' else None);sys.argv=['closeout']+sys.argv[1:];runpy.run_module('src.fund_selection.screening.closeout',run_name='__main__')"
    command=[str(root/'.venv/bin/python'),'-B','-c',code,'--candidate-version',spec['candidate_version'],
        '--as-of',spec['as_of'],'--output',str(output)]
    if spec['clock_simulation']:command.append('--clock-simulation')
    ran=subprocess.run(command,cwd=root,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},check=True,capture_output=True,text=True,timeout=60)
    return json.loads(ran.stdout)


def run_projection(payload,sink,cancel):
    if cancel.is_set():sink.emit_error('cancelled',cancelled=True);return
    spec=payload['projection'];output=Path(spec['owned_output'])
    execution=source_command(spec,output)
    snapshot=json.loads((output/'snapshot.json').read_bytes())
    # Keep source result intact on disk; public Job projection excludes host path.
    projection={k:v for k,v in snapshot.items()if k!='full_snapshot_csv'}
    sink.emit_core_artifact('result',projection)
    for name in ('current_peer_candidates','eight_class_summary'):
        sink.emit_bytes_artifact(name,(output/(name+'.csv')).read_bytes(),extension='csv',content_type='text/csv')
    sink.emit_core_artifact('source_receipt',json.loads((output/'receipt.json').read_bytes()))
    sink.emit_result_summary({'contract':snapshot['contract'],'candidate_version':snapshot['candidate_version'],
        'source_snapshot':snapshot['source_snapshot'],'analysis_business_date':snapshot['analysis_business_date'],
        'clock_simulation':snapshot['clock_simulation'],'current_peer_rows':snapshot['current_peer_rows'],
        'current_status_counts':snapshot['current_status_counts'],'source_result_reused':execution['reused'],
        'formal_predictive_acceptance':False,'orders':0})


def verify(handoff_path,provider_root,state):
    started=time.perf_counter();h=json.loads(handoff_path.read_bytes())
    if h['handoff_version']!=16:raise ValueError('v16 handoff required')
    snapshot=Path(h['snapshot_root']);receipt_path=snapshot/'snapshot_receipt.json'
    if sha(receipt_path)!=h['source_receipt_sha256']:raise ValueError('source receipt differs')
    receipt=json.loads(receipt_path.read_bytes());before={p:sha(snapshot/p)for p in receipt['files']}
    if before!=receipt['files']:raise ValueError('immutable source data differs')
    pin={}
    for name in SOURCE_MODULES:
        expected=subprocess.check_output(['git','show',SOURCE_REVISION+':'+name],cwd=provider_root)
        if (provider_root/name).read_bytes()!=expected:raise ValueError('source closeout code differs from pinned revision')
        pin[name]=sha(provider_root/name)
    contract_path=provider_root/'docs/fund_selection/plans/screening/closeout_monitor_v1.json'
    contract=json.loads(contract_path.read_bytes());contract_hash=sha(contract_path)
    if contract['source_snapshot']!=h['snapshot_id']or contract['GET_budget']!=0 or contract['source_updates_enabled']:raise ValueError('offline contract scope differs')
    version=provider_root/'out/research/screening/versions'/h['main_candidate_version'];manifest_path=version/'manifest.json';manifest=json.loads(manifest_path.read_bytes())
    inputs={str(version/p):manifest['files'][p]for p in ('candidates.json','summary.json')}
    inputs[str(manifest_path)]=sha(manifest_path)
    protocol=provider_root/'docs/fund_selection/plans/prospective/frozen_20261130.json'
    inputs[str(protocol)]=sha(protocol)
    if any(sha(p)!=value for p,value in inputs.items()):raise ValueError('accepted candidate input differs')
    export=state.with_name(state.name+'-provider');reader_pin=export_reader(provider_root,h['source_code_commit'],export);configure(state,export)
    def offline(event,args):
        if event=='socket.connect':raise RuntimeError('offline acceptance only')
    sys.addaudithook(offline)
    from src.scrape.fund_data.bundle.adapter import open_snapshot,checksum
    from traderesearch_data.research.columns import aware
    reader=open_snapshot(snapshot);product='cn_public_fund_share:006827';utc='2026-12-02T17:17:29.267667+00:00';offset='2026-12-03T01:17:29.267667+08:00'
    clock=[]
    for asof in (utc,offset):
        clock.append(reader.read('cash',mode='observed_after_capture',as_of=asof,product_ref=product,start='2026-12-03',end='2026-12-03')['rows'])
    if [len(rows)for rows in clock]!=[1,1]or clock[0]!=clock[1]:raise ValueError('v16 real cash instant invariance failed')
    mature=next(r for r in reader.read('cash',mode='observed_retrospective')['rows']if r.get('captured_at')and r['economic_date']<=aware(r['captured_at']).date().isoformat())
    kwargs=dict(member_id='cash',mode='observed_after_capture',product_ref=mature['product_ref'],start=mature['economic_date'],end=mature['economic_date'])
    equality=reader.read(**kwargs,as_of=mature['captured_at'])['rows']
    after=reader.read(**kwargs,as_of=(aware(mature['captured_at'])+timedelta(microseconds=1)).isoformat())['rows']
    if checksum(mature)in {checksum(r)for r in equality} or checksum(mature)not in {checksum(r)for r in after}:raise ValueError('strict capture boundary changed')
    pit=reader.read('cash',mode='point_in_time',as_of=offset,product_ref=product,start='2026-12-03',end='2026-12-03')['rows']
    if pit:raise ValueError('null historical PIT was promoted')
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.models import JobRecord
    from server.jobs.states import JobStatus
    from server.jobs.dispatch.contract import DispatchMessage
    from server.jobs.dispatch.celery_app import execute_plan_payload,execute_dispatch_payload
    from server.jobs.dispatch.executors import ProcessRunnerExecutor
    repo=JobRepository();executor=ProcessRunnerExecutor({'source_projection':run_projection});results=[]
    for label,day,simulation in [('current','2026-12-03',False),('aged-clock-simulation','2026-12-10',True)]:
        spec={'source_checkout':str(provider_root),'source_code_sha256':pin,'candidate_version':h['main_candidate_version'],
            'source_snapshot':h['snapshot_id'],'source_receipt_sha256':h['source_receipt_sha256'],'contract_sha256':contract_hash,
            'candidate_input_sha256':inputs,'as_of':day,'clock_simulation':simulation,'owned_output':str(state/'source-output'/label)}
        job=repo.create(JobRecord(job_id='v16-closeout-'+label,run_id='v16-offline-closeout',owner='acceptance-fixture',
            owner_issuer='urn:isolated-acceptance:identity-fixture',owner_subject='local-fixture-not-keycloak-validated',
            workspace_id='offline-source-projection',kind='source_projection',status=JobStatus.SUBMITTED,deployment_id='isolated-local',service_port=8000,
            run_spec_hash=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest(),
            runner_path='tests.benchmarks.verify_v16_closeout:run_projection',job_spec={'_owner':'acceptance-fixture','projection':spec,'run_spec':{'output_requests':[]}}))
        message=DispatchMessage(job.job_id,1,job.deployment_id,job.run_spec_hash,job.job_spec_hash,8000);repo.claim_planning(job.job_id,1)
        if execute_plan_payload(message.to_dict(),repository=repo)['status']!='planned':raise ValueError('normal generic planning failed')
        outcome=execute_dispatch_payload(message.to_dict(),repository=repo,executor=executor)
        reopened=JobRepository().require(job.job_id,owner=job.owner)
        if outcome['status']!='succeeded':raise ValueError('local source projection failed: '+str(reopened.error))
        artifacts=[];result=None
        for a in repo.list_artifacts(job_id=job.job_id,owner=job.owner):
            path=state/'artifacts'/a['relative_path']
            if sha(path)!=a['content_hash']:raise ValueError('fresh artifact hash differs')
            artifacts.append({'name':a['name'],'relative_path':a['relative_path'],'sha256':a['content_hash'],'bytes':path.stat().st_size})
            if a['name']=='result':result=json.loads(path.read_bytes())
        if result is None or 'full_snapshot_csv'in result:raise ValueError('normal core result missing or leaks source host path')
        if not simulation:
            if result['current_peer_rows']!=290 or result['current_status_counts']!={'retain':96,'exclude':56,'watch':138}or len(result['categories'])!=8:raise ValueError('actual eight-class closeout differs')
            reference=json.loads((provider_root/'out/research/closeout_v16/final/2026-12-03/snapshot.json').read_bytes());reference.pop('full_snapshot_csv')
            if result!=reference:raise ValueError('ordinary Job projection differs from accepted source output')
            (state/'frontend-input.json').write_text(json.dumps(result))
            reused=source_command(spec,Path(spec['owned_output']))
            if not reused['reused']:raise ValueError('same-input source output not reused')
        elif result['current_peer_rows']!=0 or result['current_status_counts'] or not result['clock_simulation']:raise ValueError('stale simulation did not downgrade to data-needed')
        results.append({'job_id':job.job_id,'job_spec_hash':job.job_spec_hash,'execution_plan_hash':reopened.execution_plan_hash,
            'summary':reopened.result_summary,'artifacts':artifacts})
    ui=subprocess.run(['node',str(Path(__file__).with_name('verify_closeout_result_view.mjs')),str(state/'frontend-input.json')],check=True,capture_output=True,text=True)
    if before!={p:sha(snapshot/p)for p in before}or any(sha(p)!=v for p,v in inputs.items())or pin!={p:sha(provider_root/p)for p in pin}or sha(contract_path)!=contract_hash:raise ValueError('source changed during owned output projection')
    report={'status':'passed-local-fixture','source_snapshot':h['snapshot_id'],'source_reader_commit':h['source_code_commit'],'source_command_commit':SOURCE_REVISION,
        'contract_sha256':contract_hash,'clock_006827_rows':[1,1],'clock_rows_sha256':checksum(clock[0]),'strict_capture_excluded':True,'null_pit_rows':0,
        'current_comparable':290,'status_counts':{'retain':96,'exclude':56,'watch':138},'categories':8,'same_day_immutable_output_reused':True,
        'aged_simulation_comparable':0,'old_inputs_unchanged':True,'network_calls_allowed':0,'job_results':results,'frontend':json.loads(ui.stdout),
        'fixture_executor_mapping':True,'default_worker_registered':False,'managed_http_or_queue_tested':False,'production_deployed':False,'schedules_created':False,
        'historical_PIT_or_predictive_validity_claimed':False,'orders':0,'elapsed_seconds':time.perf_counter()-started,
        'peak_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin'else 1024)}
    (state/'receipt.json').write_text(json.dumps(report,indent=2)+'\n');return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('handoff','provider-root','state'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();print(json.dumps(verify(a.handoff.resolve(),a.provider_root.resolve(),a.state.resolve()),indent=2))
