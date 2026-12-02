"""Actual isolated AMQP planning/execution plus durable Job/result read-back.

Synthetic source/identity only. This proves RabbitMQ authentication and dispatch,
not Keycloak login, fund input availability, CouchDB or a full T/TL backtest.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def wait_authenticated_amqp(url,timeout=30,connection_factory=None,clock=time.monotonic,sleep=time.sleep):
    """Prove protocol authentication, vhost and channel access before any Job."""
    from kombu import Connection
    from amqp.exceptions import AccessRefused, RecoverableConnectionError
    if connection_factory is None: connection_factory=Connection
    start=clock();deadline=start+timeout;attempts=0;last_error=None
    while clock()<deadline:
        attempts+=1
        remaining=max(.01,min(3,deadline-clock()))
        try:
            with connection_factory(url,connect_timeout=remaining,
                    transport_options={'read_timeout':remaining,'write_timeout':remaining}) as connection:
                connection.ensure_connection(max_retries=0,timeout=remaining,reraise_as_library_errors=False)
                channel=connection.channel()
                channel.close()
            return dict(authenticated=True,channel_opened=True,attempts=attempts,
                        elapsed_seconds=clock()-start,last_transient_error=last_error)
        except AccessRefused:
            raise  # An invalid identity is a failure, never a readiness success/retry.
        except (ConnectionRefusedError,ConnectionResetError,BrokenPipeError,TimeoutError,RecoverableConnectionError) as exc:
            last_error=type(exc).__name__
            left=deadline-clock()
            if left>0: sleep(min(.5,left))
    raise TimeoutError(f'isolated authenticated AMQP readiness timeout (attempts={attempts}, last={last_error})')


def synthetic_source(state):
    from dataclasses import asdict
    from traderesearch_data.bundles import parse_bundle_manifest, bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.research.columns import ResearchColumn
    raw = dict(schema_version=2,bundle_id='isolated-synthetic',version='1',label='Synthetic only',
        provisioner='user',execution_location='server',entrypoints=[],
        members=[dict(id='nav',kind='market_data',data_type='synthetic.numeric.v1',frequency=None,
            related_members=[],integrations={'research_columns':'queue_fixture_reader:open_snapshot'},
            update_policy=dict(mode='immutable_snapshot',revision_policy='content_digest',max_staleness_seconds=None,replay_policy='frozen_input'),
            data_columns=[dict(key='value',value_type='float64',source_column='value',native_column=None,factor_name_token='Value',adjustment=None)])],
        product_bindings=[dict(product_ref=p,member_id='nav',source_product_ref=p) for p in ('A','C','B')])
    bundle=parse_bundle_manifest(raw)
    installation=BundleInstallation('isolated','queue-node','synthetic-install','isolated-synthetic','1',bundle_content_fingerprint(bundle),'owner')
    folder=state/'inventory'/'synthetic';folder.mkdir(parents=True)
    (folder/'bundle.json').write_text(json.dumps(raw))
    (folder/'research-installation.json').write_text(json.dumps(dict(installation=asdict(installation),snapshot_id='synthetic',content_revision='synthetic-v1',snapshot_root=str(folder),reader_integration='research_columns')))
    rows=[dict(product_ref=p,economic_date=day,value=v,source_ref='synthetic-only')
        for day,values in [('2026-01-01',[2.,2.,3.]),('2026-01-02',[1.,None,2.])]
        for p,v in zip(('A','C','B'),values)]
    (folder/'rows.json').write_text(json.dumps(rows))
    (state/'queue_fixture_reader.py').write_text("""import json
from pathlib import Path
from traderesearch_data.research.columns import digest
class Reader:
    def __init__(self,root): self.root=root
    def read(self,member_id,**kwargs):
        rows=json.loads((Path(self.root)/'rows.json').read_text())
        return {'rows':rows,'read_receipt':dict(member_id=member_id,**kwargs,snapshot_id='synthetic',content_revision='synthetic-v1',rows=len(rows),normalized_rows_sha256=digest(rows))}
def open_snapshot(root): return Reader(root)
""")
    sys.path.insert(0,str(state))
    from sources import registry
    registry.BUNDLE_ROOT=folder.parent;registry.installed_bundles(refresh=True)
    return ResearchColumn(installation,'nav','value','synthetic','synthetic-v1',('A','C','B'),'observed_retrospective')


def main():
    import nautilus_trader._libnautilus as native
    with Path(native.__file__).open('rb') as stream:
        native_sha=hashlib.file_digest(stream,'sha256').hexdigest()
    if native_sha!='cb59c51a0d8a0da600b1b9148fee7351a26e3c98ec10948c596bbb5a2146cdd7':
        raise ValueError('native binary differs from admitted phase1 runtime')
    state = Path('/shared-cache')
    os.environ.update(FACTORTESTER_JOB_DB=str(state/'jobs.sqlite'),
        GTHT_JOB_ARTIFACT_ROOT=str(state/'artifacts'), XDG_CACHE_HOME=str(state/'cache'),
        MPLCONFIGDIR=str(state/'mpl'), TR_SHARED_DATA_CACHE_ROOT=str(state/'column-cache'),
        TR_SHARED_DATA_CACHE_BYTES=str(8*1024**2), FACTORTESTER_DEPLOYMENT_ID='isolated-queue',
        FACTORTESTER_SERVICE_PORT='8000', FACTORTESTER_JOB_QUEUE='tr443.acceptance',
        FACTORTESTER_BROKER_URL='amqp://guest:guest@127.0.0.1:5672//', TR_MANAGER_ENDPOINT='')
    broker_ready=wait_authenticated_amqp(os.environ['FACTORTESTER_BROKER_URL'])
    (state/'amqp-readiness.json').write_text(json.dumps(broker_ready,indent=2))
    import settings
    from scripts import data_dir
    settings.CACHE_DB_PATH = state/'jobs.sqlite'
    data_dir.CACHE_DB_PATH = settings.CACHE_DB_PATH
    import sqlite3
    from tools.data.sqlite.factor_source_store import _ensure_schema
    with sqlite3.connect(settings.CACHE_DB_PATH) as conn:
        _ensure_schema(conn)
    selection = synthetic_source(state)
    os.environ['TR_SOURCE_BUNDLE_ROOT'] = str(state/'inventory')
    os.environ['PYTHONPATH'] = '/data-io:'+str(state)+':/opt/factortester/app'
    from verify_declared_research_job import factor_payload
    payload = factor_payload(selection, state)
    from server.jobs.models import JobRecord
    from server.jobs.states import JobStatus
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.dispatch.contract import DispatchMessage, RESEARCH_PROCESS_RUNNER_PATHS
    from server.jobs.dispatch.dispatcher import KombuPublisher, DispatchRunner
    from server.jobs.dispatch.outbox import DispatchOutbox
    repo = JobRepository(settings.CACHE_DB_PATH)
    job = repo.create(JobRecord(job_id='isolated-queue-factor', run_id='isolated-run', owner='owner',
        owner_issuer='urn:isolated:identity-fixture', owner_subject='synthetic-local-owner',
        workspace_id='isolated', kind='factor_evaluation', status=JobStatus.SUBMITTED,
        deployment_id='isolated-queue', service_port=8000, job_spec=payload, run_spec_hash='e'*64,
        runner_path=RESEARCH_PROCESS_RUNNER_PATHS['factor_evaluation']))
    message = DispatchMessage(job.job_id, 1, job.deployment_id, job.run_spec_hash, job.job_spec_hash, 8000)
    from kombu import Connection
    # Authenticate against this disposable loopback-only broker, and verify
    # wrong credentials fail. No Manager/public identity is exercised.
    try:
        with Connection('amqp://guest:invalid-isolated-probe@127.0.0.1:5672//',connect_timeout=3) as wrong:
            wrong.connect()
    except __import__("amqp.exceptions", fromlist=["AccessRefused"]).AccessRefused:
        broker_rejects_wrong_password=True
    else:
        raise ValueError('isolated broker accepted wrong credentials')
    publisher = KombuPublisher(os.environ['FACTORTESTER_BROKER_URL'], queue='tr443.acceptance')
    queue = publisher.target_queue(message)
    with (state/'worker.log').open('w') as log:
        worker = subprocess.Popen([sys.executable, '-m', 'celery', '-A', 'server.jobs.dispatch.worker_app',
            'worker', '--pool=prefork', '--concurrency=1', '--prefetch-multiplier=1',
            '--without-gossip', '--without-mingle', '--without-heartbeat', '-Q', queue, '--loglevel=WARNING'],
            stdout=log, stderr=subprocess.STDOUT)
        try:
            repo.claim_planning(job.job_id, 1)
            publish_started=time.monotonic()
            publisher.publish_plan(message)
            planning_confirm_seconds=time.monotonic()-publish_started
            end = time.monotonic()+90
            while time.monotonic()<end:
                current = repo.load(job.job_id)
                if current.status == JobStatus.QUEUED: break
                if current.status == JobStatus.FAILED or worker.poll() is not None:
                    raise RuntimeError('queue planner failed: '+str(current.error))
                time.sleep(.2)
            else: raise TimeoutError('actual AMQP planning timeout')
            publish_started=time.monotonic()
            dispatched = DispatchRunner(DispatchOutbox(settings.CACHE_DB_PATH), publisher).run_once()
            execution_confirm_seconds=time.monotonic()-publish_started
            if dispatched['sent'] != 1: raise RuntimeError('expected exactly one actual outbox publish')
            end=time.monotonic()+60
            while time.monotonic()<end:
                current = JobRepository(settings.CACHE_DB_PATH).load(job.job_id)
                if current.status == JobStatus.SUCCEEDED: break
                if current.status == JobStatus.FAILED or worker.poll() is not None:
                    raise RuntimeError('queue execution failed: '+str(current.error))
                time.sleep(.2)
            else: raise TimeoutError('actual AMQP execution timeout')
            if current.worker_pid == os.getpid(): raise RuntimeError('task did not execute in a separate worker')
            if current.result_summary.get('finite_values') != 5: raise RuntimeError('native factor result differs')
            files = [p for p in (state/'artifacts').rglob('*.json')]
            series = next(json.loads(p.read_text()) for p in files if p.name == 'factor_series_data.json')
            if len(series['series']) != 3: raise RuntimeError('persisted factor series missing')
            # Duplicate broker redelivery must not run the completed Job again.
            publisher.publish(message)
            time.sleep(1)
            again = JobRepository(settings.CACHE_DB_PATH).load(job.job_id)
            if again.finished_at != current.finished_at: raise RuntimeError('duplicate redelivery reran Job')
            memory_peak=int(Path('/sys/fs/cgroup/memory.peak').read_text())
            memory_max=int(Path('/sys/fs/cgroup/memory.max').read_text())
            swap_max=int(Path('/sys/fs/cgroup/memory.swap.max').read_text())
            if memory_max!=1024**3 or swap_max!=0: raise ValueError('actual worker memory/swap limit differs')
            result = dict(status='passed', actual_amqp=True, synthetic_source=True,
                native_sha256=native_sha, memory_peak_bytes=memory_peak, memory_max_bytes=memory_max,
                memory_swap_max_bytes=swap_max, broker_rejects_wrong_password=broker_rejects_wrong_password,
                broker_authenticated_readiness=broker_ready,
                broker_identity='isolated-disposable-local-guest', keycloak_authenticated=False,
                production_registered=False, couchdb_tested=False, orders=0,
                controller_pid=os.getpid(), worker_pid=current.worker_pid, job_id=job.job_id,
                finite_values=5, outbox_sent=dispatched['sent'], duplicate_terminal_unchanged=True,
                publisher_confirmation_completed=True, planning_confirm_seconds=planning_confirm_seconds,
                execution_outbox_confirm_seconds=execution_confirm_seconds,
                artifacts=[dict(name=p.name,sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in files])
        finally:
            worker.terminate()
            try: worker.wait(timeout=10)
            except subprocess.TimeoutExpired:
                worker.kill(); worker.wait(timeout=5)
                raise RuntimeError('worker did not stop gracefully; no post-stop persistence claim')
    # Reopen after the executing worker and its prefork child have stopped.
    # This is local filesystem/SQLite persistence, not central CouchDB proof.
    fresh=json.loads(subprocess.check_output([sys.executable,__file__,'--readback'],text=True,timeout=20))
    if fresh['reader_pid'] in {os.getpid(),current.worker_pid} or fresh['job_id']!=job.job_id:
        raise RuntimeError('fresh-process persistence reader identity mismatch')
    expected={row['name']:row['sha256'] for row in result['artifacts']}
    if fresh['artifacts']!=expected or fresh['finite_values']!=5:
        raise RuntimeError('persisted result changed after worker stopped')
    result['fresh_process_readback']=fresh
    (state/'probe.json').write_text(json.dumps(result,indent=2))


def readback(state):
    import settings
    from scripts import data_dir
    settings.CACHE_DB_PATH=state/'jobs.sqlite'
    data_dir.CACHE_DB_PATH=settings.CACHE_DB_PATH
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.states import JobStatus
    record=JobRepository(settings.CACHE_DB_PATH).load('isolated-queue-factor')
    if record is None or record.status!=JobStatus.SUCCEEDED:
        raise RuntimeError('fresh reader did not find a succeeded Job')
    artifacts={p.name:hashlib.sha256(p.read_bytes()).hexdigest()
               for p in (state/'artifacts').rglob('*.json')}
    if 'factor_series_data.json' not in artifacts or 'factor_series_receipt.json' not in artifacts:
        raise RuntimeError('persisted series/receipt missing')
    return dict(reader_pid=os.getpid(),job_id=record.job_id,finite_values=record.result_summary['finite_values'],
                artifacts=artifacts)


if __name__ == '__main__':
    if sys.argv[1:]==['--readback']:
        print(json.dumps(readback(Path('/shared-cache'))))
    else:
        main()
