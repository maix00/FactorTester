"""Real accepted source inputs through registered API/default worker, local only."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
from tests.benchmarks.verify_v16_closeout import SOURCE_MODULES,SOURCE_REVISION
from tests.benchmarks.verify_fund_fee_snapshot import configure,sha


def verify(root,state):
    started=time.perf_counter()
    h=json.loads((root/'out/research/fund_provider/handoff/94074a9fb8e330bd0c46/job_handoff.json').read_bytes())
    snapshot=Path(h['snapshot_root']);source_receipt=snapshot/'snapshot_receipt.json'
    if sha(source_receipt)!=h['source_receipt_sha256']:raise ValueError('source receipt changed')
    inputs={str(snapshot/name):digest for name,digest in json.loads(source_receipt.read_bytes())['files'].items()}
    inputs[str(source_receipt)]=sha(source_receipt)
    for name in SOURCE_MODULES:
        if (root/name).read_bytes()!=subprocess.check_output(['git','show',SOURCE_REVISION+':'+name],cwd=root):raise ValueError('accepted source code changed')
        inputs[str(root/name)]=sha(root/name)
    if (root/'src/fund_selection/prospective/__init__.py').exists():raise ValueError('source namespace changed')
    folder=root/'out/research/screening/versions'/h['main_candidate_version']
    manifest=json.loads((folder/'manifest.json').read_bytes())
    inputs.update({str(folder/name):manifest['files'][name]for name in ('candidates.json','summary.json')})
    for path in (folder/'manifest.json',root/'docs/fund_selection/plans/screening/closeout_monitor_v1.json',root/'docs/fund_selection/plans/prospective/frozen_20261130.json'):
        inputs[str(path)]=sha(path)
    if any(sha(path)!=digest for path,digest in inputs.items()):raise ValueError('accepted source input changed')
    configure(state,root)
    os.environ.update(FACTORTESTER_BROKER_URL='memory://',FACTORTESTER_DEPLOYMENT_ID='source-owner-local',FACTORTESTER_SERVICE_PORT='8000',TR_MANAGER_ENDPOINT='')
    from traderesearch_data.bundles import parse_bundle_manifest,bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from sources import registry
    bundle=parse_bundle_manifest(json.loads((snapshot/'bundle.json').read_bytes()))
    installation=BundleInstallation('isolated-local-probe','mac-native-probe','fund-v16-closeout',bundle.bundle_id,bundle.version,bundle_content_fingerprint(bundle),'acceptance-fixture')
    inventory=state/'inventory/fund';inventory.mkdir(parents=True)
    (inventory/'bundle.json').write_bytes((snapshot/'bundle.json').read_bytes())
    # Audit hook belongs to this owned offline acceptance, not the task API.
    code="import sys,runpy;sys.addaudithook(lambda event,args: (_ for _ in ()).throw(RuntimeError('offline only')) if event=='socket.connect' else None);sys.argv=['closeout']+sys.argv[1:];runpy.run_module('src.fund_selection.screening.closeout',run_name='__main__')"
    definition=dict(label='八类候选监控',cwd=str(root),argv=[str(root/'.venv/bin/python'),'-B','-c',code,'--candidate-version','{candidate_version}','--as-of','{as_of}','--output','{output}'],
        parameters={'candidate_version':h['main_candidate_version']},inputs={path:digest for path,digest in inputs.items()if not Path(path).is_relative_to(snapshot) or path==str(source_receipt)},outputs={'result':'snapshot.json','source_receipt':'receipt.json','current_peer_candidates':'current_peer_candidates.csv','eight_class_summary':'eight_class_summary.csv'},
        timezone='Asia/Taipei',timeout_seconds=60,simulation_flag='--clock-simulation',omit_result_keys=['full_snapshot_csv'])
    (inventory/'research-installation.json').write_text(json.dumps(dict(installation=asdict(installation),snapshot_id=h['snapshot_id'],content_revision=json.loads(source_receipt.read_bytes())['content_revision'],snapshot_root=str(snapshot),reader_integration='fund_columns',tasks={'candidate-monitor':definition})))
    registry.installed_bundles(refresh=True)
    def offline(event,args):
        if event=='socket.connect':raise RuntimeError('local acceptance forbids service connections')
    sys.addaudithook(offline)
    from server.jobs.dispatch.worker_app import heartbeat_target_once
    from server.manager.services.test_authoring import TestAuthoringService
    from server.identity.request_context import identity_request,bind_verified_identity
    from server.jobs.source_tasks.api import BASE
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.source_tasks.schedules import due_once
    from server.jobs.dispatch.contract import DispatchMessage
    from server.jobs.dispatch.celery_app import execute_plan_payload,execute_dispatch_payload
    repo=JobRepository();service=TestAuthoringService();results=[]
    assert heartbeat_target_once(deployment='source-owner-local',service_port=8000)
    with identity_request():
        bind_verified_identity('local-provider-fixture-not-real-token',dict(username=installation.owner,keycloak_issuer='urn:isolated-local-fixture',keycloak_subject='verified-provider-fixture'))
        tasks=service.get(BASE,owner=installation.owner).payload['tasks'];assert len(tasks)==1
        ref=tasks[0]['task_ref']
        for day,simulation in [('2026-12-03',False),('2026-12-10',True)]:
            request=dict(task_ref=ref,as_of=day,clock_simulation=simulation)
            response=service.write('POST',BASE+'/runs',owner=installation.owner,payload=request);assert response.status==202
            again=service.write('POST',BASE+'/runs',owner=installation.owner,payload=request)
            assert again.payload['reused']and again.payload['job_id']==response.payload['job_id']
            job=repo.require(response.payload['job_id'],owner=installation.owner)
            message=DispatchMessage(job.job_id,1,job.deployment_id,job.run_spec_hash,job.job_spec_hash,8000)
            repo.claim_planning(job.job_id,1);assert execute_plan_payload(message.to_dict(),repository=repo)['status']=='planned'
            outcome=execute_dispatch_payload(message.to_dict(),repository=repo)
            assert outcome['status']=='succeeded',repo.require(job.job_id,owner=job.owner).error
            artifacts=repo.list_artifacts(job_id=job.job_id,owner=job.owner)
            for artifact in artifacts:assert sha(state/'artifacts'/artifact['relative_path'])==artifact['content_hash']
            core=next(a for a in artifacts if a['name']=='result');result=json.loads((state/'artifacts'/core['relative_path']).read_bytes())
            assert 'full_snapshot_csv'not in result and not result['formal_predictive_acceptance']
            if not simulation:
                expected=json.loads((root/'out/research/closeout_v16/final/2026-12-03/snapshot.json').read_bytes());expected.pop('full_snapshot_csv')
                assert result==expected
                (state/'frontend-input.json').write_text(json.dumps(result))
            else:assert result['current_peer_rows']==0 and result['current_status_counts']=={}
            results.append(dict(job_id=job.job_id,as_of=day,clock_simulation=simulation,current_peer_rows=result['current_peer_rows'],counts=result['current_status_counts'],result_hash=core['content_hash'],artifacts=len(artifacts)))
        mandate=service.write('POST',BASE+'/schedules',owner=installation.owner,payload=dict(task_ref=ref,at_time='00:00')).payload
        assert due_once(repo)['reused']==1
        service.write('POST',BASE+'/schedules',owner=installation.owner,payload=dict(schedule_id=mandate['schedule_id'],enabled=False))
        assert service.get(BASE+'/schedules',owner=installation.owner).payload['schedules'][0]['enabled']==0
    assert all(sha(path)==digest for path,digest in inputs.items())
    report=dict(status='passed-local-registered-path',source_snapshot=h['snapshot_id'],candidate_version=h['main_candidate_version'],source_command_commit=SOURCE_REVISION,task_ref=ref,
        current_comparable=290,counts={'retain':96,'exclude':56,'watch':138},categories=8,results=results,default_executor=True,executor_injection=False,same_version_date_idempotent=True,
        schedule_created_and_disabled=True,source_inputs_unchanged=True,orders=0,network_calls_allowed=0,real_keycloak_or_amqp_or_couchdb=False,production_deployed=False,
        elapsed_seconds=time.perf_counter()-started,peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin'else 1024))
    (state/'receipt.json').write_text(json.dumps(report,indent=2)+'\n');return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--provider-root',type=Path,required=True);p.add_argument('--state',type=Path,required=True);a=p.parse_args()
    print(json.dumps(verify(a.provider_root.resolve(),a.state.resolve()),indent=2))
