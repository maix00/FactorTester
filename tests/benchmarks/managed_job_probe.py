"""Real normal Manager/AMQP/Rust/CouchDB chain; synthetic source, no orders.

Runs only inside the isolated Linux namespace. No authentication replacement,
request-context injection, direct Job creation or direct task execution.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit, urlencode

if __package__:
    from . import managed_job_realm as realm
else:
    import managed_job_realm as realm

STATE = Path('/shared-cache')
SOURCE = Path('/data-io/source')
BASE = 'http://127.0.0.1:7998'
COUCH = 'http://127.0.0.1:5984'
COUCH_USER = 'isolated-backend'
COUCH_PASSWORD = 'isolated-couch-fixture-only'
NATIVE_SHA = 'cb59c51a0d8a0da600b1b9148fee7351a26e3c98ec10948c596bbb5a2146cdd7'


def write(name, value):
    path = STATE/name
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(value, indent=2))
    temporary.replace(path)


def environment(revision):
    patch=os.environ.get('TR_ISOLATED_SERVICE_PATCH_ROOT','')
    if patch and patch!='/shared-cache/service-patch': raise ValueError('unexpected isolated service patch mount')
    imports=f'{SOURCE}:'+((patch+':') if patch else '')+f'/data-io:{STATE}:/opt/factortester/app'
    return {**realm.runtime_environment(),
        'FACTORTESTER_IMMUTABLE_SOURCE':'1', 'GTHT_SOURCE_REVISION':revision,
        'TR_SOURCE_BUNDLE_ROOT':str(STATE/'inventory'),
        'TR_MANAGER_ENDPOINT':'', 'FACTORTESTER_JOB_DB':str(STATE/'jobs.sqlite'),
        'GTHT_JOB_ARTIFACT_ROOT':str(STATE/'data/job-results'),
        'FACTORTESTER_DEPLOYMENT_ID':'source-8000','GTHT_DEPLOYMENT_ID':'source-8000',
        'FACTORTESTER_SERVICE_PORT':'8000','FACTORTESTER_JOB_QUEUE':'tr443.acceptance',
        'FACTORTESTER_BROKER_URL':'amqp://guest:guest@127.0.0.1:5672//',
        'FACTORTESTER_COUCHDB_URL':f'http://{COUCH_USER}:{COUCH_PASSWORD}@127.0.0.1:5984',
        'FACTORTESTER_COUCHDB_USER':COUCH_USER,'FACTORTESTER_COUCHDB_PASSWORD':COUCH_PASSWORD,
        'FACTORTESTER_COUCHDB_DB':'tr443_acceptance','TRADERESEARCH_COUCHDB_AUTHORITY':'1',
        'FACTORTESTER_WORKER_MAX_MEMORY_KB':'1000000','FACTORTESTER_TARGET_HEARTBEAT_SECONDS':'5',
        'FACTORTESTER_DISPATCH_INTERVAL':'0.5','FACTORTESTER_WAITRESS_THREADS':'2',
        'DERIVED_ARTIFACT_AUTO_ENSURE':'0','FACTORTESTER_HOT_RELOAD':'0',
        'FACTORTESTER_SERVICE_DEBUG':'0','WERKZEUG_USE_RELOADER':'0','BROWSER':'/bin/true',
        'FLASK_SECRET_KEY':'isolated-fixture-session-key',
        'HOME':str(STATE),'XDG_CACHE_HOME':str(STATE/'cache'),'MPLCONFIGDIR':str(STATE/'mpl'),
        'TR_SHARED_DATA_CACHE_ROOT':str(STATE/'column-cache'),
        'PYTHONPATH':imports,
        'PYTHONDONTWRITEBYTECODE':'1','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','RAYON_NUM_THREADS':'1',
        'NO_PROXY':'127.0.0.1,localhost','no_proxy':'127.0.0.1,localhost'}



def run_request(workspace_id,revision,payload):
    sources={}
    for factor in payload['factors']:
        family=factor['identity']['family_alias'];source=factor.get('source_code')
        if not isinstance(source,str) or not source.strip():raise ValueError('synthetic factor source missing')
        if family in sources and sources[family]!=source:raise ValueError('conflicting synthetic family source')
        sources[family]=source
    return {'workspace_id':workspace_id,'configuration_revision':revision,
        'analyses':['factor_evaluation'],'output_requests':['factor_series_values'],
        'transient_factor_sources':[{'path':f'custom_factors/{family}.py','source_code':source}
            for family,source in sources.items()]}


def service_path(path,**query):
    """Use this actual isolated Manager identity, not an invented node ID."""
    return path+'?'+urlencode({'port':8000,'server_id':realm.MANAGER,**query})


def http_error_diagnostic(status,url,method,body):
    """Finite normal-error categories only; never retain provider response text."""
    category='http_error';format='non_json';oversize=len(body)>4096
    if not oversize:
        try:
            value=json.loads(body);format='json'
        except (ValueError,UnicodeDecodeError):value={}
        if isinstance(value,dict):
            categories={
                'port is not an active service published by this server':'selected_service_not_published',
                'port must be an integer or all':'invalid_service_port',
                'port must be an integer':'invalid_service_port',
                '不支持的任务范围':'unsupported_job_scope'}
            error=value.get('error')
            category=categories.get(error,'unclassified_json_error') if isinstance(error,str) else 'unclassified_json_error'
    return {'status':int(status),'path':urlsplit(url).path,'method':method,
        'category':category,'response_format':format,'response_oversize':oversize}


def request(url, *, token='', method='GET', payload=None, basic=False):
    headers = {}
    if token: headers['Authorization'] = 'Bearer '+token
    if basic:
        import base64
        headers['Authorization'] = 'Basic '+base64.b64encode(f'{COUCH_USER}:{COUCH_PASSWORD}'.encode()).decode()
    data = None
    if payload is not None:
        data = json.dumps(payload).encode(); headers['Content-Type'] = 'application/json'
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=headers), timeout=10) as response:
            value = response.read(4*1024**2+1)
            if len(value)>4*1024**2: raise ValueError('bounded HTTP response exceeded')
            return response.status, value
    except urllib.error.HTTPError as exc:
        try:
            exc.safe_diagnostic=http_error_diagnostic(exc.code,url,method,exc.read(4097))
        finally:
            exc.close()
        raise




def initialize_couch(requester=None):
    """Normal authenticated single-node setup and verified DB replication."""
    requester=requester or request
    def get(path):
        _,data=requester(COUCH+path,basic=True)
        return json.loads(data)
    config={key:get('/_node/_local/_config/cluster/'+key) for key in ('n','q')}
    if config!={'n':'1','q':'1'}: raise ValueError('effective isolated CouchDB cluster n/q must be one')
    receipt={}
    for name in ('_users','_replicator','_global_changes','tr443_acceptance'):
        try:
            status,_=requester(COUCH+'/'+name+'?n=1&q=1',method='PUT',basic=True)
            if status!=201: raise ValueError('database creation did not return 201')
        except urllib.error.HTTPError as exc:
            if name=='tr443_acceptance' or exc.code!=412: raise
        data=get('/'+name)
        if data.get('db_name')!=name or data.get('cluster',{}).get('n')!=1 or data.get('cluster',{}).get('q')!=1:
            raise ValueError('actual isolated database shard/replication differs')
        receipt[name]={'n':1,'q':1}
    requester(COUCH+'/tr443_acceptance/_security',method='PUT',basic=True,payload={
        'admins':{'names':[COUCH_USER],'roles':[]},'members':{'names':[COUCH_USER],'roles':[]}})
    return receipt


def wait_for(operation, *, timeout=180, children=()):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        for child in children:
            if child.poll() is not None: raise RuntimeError('required application process exited before readiness')
        try:
            value = operation()
            if value: return value
        except urllib.error.HTTPError as exc:
            if exc.code not in {404,502,503}: raise
        except (urllib.error.URLError, ConnectionError, TimeoutError): pass
        time.sleep(.5)
    raise TimeoutError('bounded isolated application readiness deadline')


def identity():
    from server.identity.keycloak import ServiceOIDCClient
    from server.identity.user_session import UserSessionVerifier
    client = ServiceOIDCClient(realm.BASE, realm.REALM, realm.CLIENT, client_secret=realm.SECRET, timeout=5)
    token = str(client.client_credentials().get('access_token') or '')
    session = UserSessionVerifier(client, issuer=f'{realm.BASE}/realms/{realm.REALM}', audience=realm.AUDIENCE).session(
        token, use_cache=False, fail_on_unavailable=True)
    if not session or not session.get('keycloak_subject') or not session.get('username'):
        raise ValueError('actual Keycloak verified identity missing')
    return token,session


def json_request(path, token, **kwargs):
    status, data = request(BASE+path, token=token, **kwargs)
    return status, json.loads(data)


def await_selected_service(token,*,running,timeout=90):
    def ready():
        if not running(): raise RuntimeError('normal backend process exited before service readiness')
        _,ports=json_request('/api/jobs/ports',token)
        if 8000 not in ports.get('ports',[]): return None
        try:
            status,value=json_request(service_path('/api/jobs',scope='mine'),token)
        except urllib.error.HTTPError as exc:
            if exc.code==400 and getattr(exc,'safe_diagnostic',{}).get('category')=='selected_service_not_published':
                return None  # a disappearing published port is retried within the same deadline
            raise
        if status!=200 or not isinstance(value.get('jobs'),list): raise ValueError('normal Job-list readiness response differs')
        return {'server_id':realm.MANAGER,'port':8000,'scope':'mine','published':True,'job_list_http_status':status}
    return wait_for(ready,timeout=timeout)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try: process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill();process.wait(timeout=5)


def verify_central_manifest(document,listing,expected,session):
    stored=document.get('document',{})
    declared=stored.get('attachments',{})
    if (stored.get('_id')!=expected['report_ref'] or stored.get('owner')!=expected['owner']
            or not stored.get('keycloak_resource_id')
            or stored.get('metadata',{}).get('owner_issuer')!=session['keycloak_issuer']
            or {name:value.partition('.')[0] for name,value in declared.items()}!=expected['artifacts']
            or {item['name'] for item in listing.get('attachments',[])}!=set(declared.values())):
        raise ValueError('central immutable document/attachment manifest differs')


def reader():
    expected = json.loads((STATE/'producer-complete.json').read_text())
    token,session = identity()  # fresh token/process, never copied from producer
    if session['keycloak_subject'] != expected['subject']: raise ValueError('reader owner differs')
    if Path(expected['former_output_root']).exists(): raise ValueError('local retained outputs still available')
    path = '/api/reports/'+quote(expected['report_ref'],safe='')
    _, document = json_request(service_path(path),token)
    _, listing = json_request(service_path(path+'/attachments'),token)
    verify_central_manifest(document,listing,expected,session)
    hashes={}
    for name, digest in expected['artifacts'].items():
        _, data = request(BASE+service_path(path+'/attachments/'+quote(name,safe='')),token=token)
        hashes[name]=hashlib.sha256(data).hexdigest()
        if hashes[name]!=digest: raise ValueError('central attachment hash differs from frozen ledger')
    if not hashes: raise ValueError('no selected central artifact read')
    write('reader.json',dict(status='passed',pid=os.getpid(),authenticated_manager_read=True,
        report_document_read=True,attachment_listing_read=True,immutable_manifest_verified=True,hashes=hashes,
        local_outputs_absent=True,owner_subject_equal=True,couch_restarted=True))


def main():
    revision=json.loads(Path('/data-io/manifest.json').read_text())['source_revision']
    os.environ.update(environment(revision))
    if '--reader' in sys.argv:
        try:reader()
        except urllib.error.HTTPError as exc:
            write('reader-error.json',{'phase':'independent_central_read','http_diagnostic':getattr(exc,'safe_diagnostic',{'category':'unclassified_http_error'})})
            raise
        return
    stages=[];processes=[];logs=[];state=None;http=None
    report=dict(status='failed',stages=stages,orders=0,production_registered=False,
        synthetic_only=True,human_login_tested=False,postgres_control_tested=False)
    def stage(name):
        stages.append(name)
        write('managed-job-progress.json',report)
    try:
        import nautilus_trader._libnautilus as native
        with Path(native.__file__).open('rb') as stream: native_sha=hashlib.file_digest(stream,'sha256').hexdigest()
        if native_sha!=NATIVE_SHA: raise ValueError('admitted native extension checksum differs')
        report['native_sha256']=native_sha
        def discovery():
            _,data=request(f'{realm.BASE}/realms/{realm.REALM}/.well-known/openid-configuration')
            value=json.loads(data)
            if value.get('issuer')!=f'{realm.BASE}/realms/{realm.REALM}': raise ValueError('issuer differs')
            return True
        report['pending_operation']='keycloak_identity'
        wait_for(discovery)
        token,session=identity()
        owner=session['username']
        stage('actual_keycloak_identity')
        from kombu import Connection
        def amqp_ready():
            with Connection(os.environ['FACTORTESTER_BROKER_URL'], connect_timeout=3,
                            transport_options={'read_timeout':3,'write_timeout':3}) as connection:
                connection.connect();channel=connection.channel();channel.close()
            return True
        report['pending_operation']='amqp_readiness'
        wait_for(amqp_ready)
        stage('authenticated_amqp_listener')
        report['pending_operation']='couch_initialization'
        wait_for(lambda: request(COUCH+'/', basic=True))
        report['couch_initialization']=initialize_couch()
        stage('authenticated_private_couch_database')
        from managed_job_source import install
        from verify_declared_research_job import factor_payload
        selection=install(STATE,owner);payload=factor_payload(selection,STATE)
        from http.server import ThreadingHTTPServer
        from server.manager.runtime import Handler,ManagerState
        state=ManagerState(SOURCE,sys.executable,data_root=STATE/'data',state_root=STATE/'manager',
            server_id=realm.MANAGER,fixed_port=8000,fixed_branch='isolated',fixed_source=SOURCE)
        handler=type('IsolatedHandler',(Handler,),{'state':state})
        http=ThreadingHTTPServer(('127.0.0.1',7998),handler)
        threading.Thread(target=http.serve_forever,daemon=True).start()
        state.start(SOURCE,8000)
        def api_ready():
            if not state.is_running(SOURCE): raise RuntimeError('normal backend process exited')
            return json_request('/api/test-authoring/research-column-sources',token)
        report['pending_operation']='manager_source_offers'
        _,offers=wait_for(api_ready)
        if not any(s['installation']['owner']==owner for s in offers['sources']):
            raise ValueError('Manager source offers do not include actual owner')
        stage('manager_internal_admission_and_source_offers')
        # Backend readiness must authenticate a real gateway request, not Manager-only authoring.
        report['pending_operation']='selected_service_readiness'
        report['selected_service']=await_selected_service(token,running=lambda:state.is_running(SOURCE))
        stage('authenticated_published_backend_and_job_list')
        report['pending_operation']='dispatch_startup'
        for label,command in (
            ('worker',[sys.executable,'-m','celery','-A','server.jobs.dispatch.worker_app','worker','--pool=prefork',
                       '--concurrency=1','--prefetch-multiplier=1','--without-gossip','--without-mingle','--without-heartbeat',
                       '-Q','tr443.acceptance.source-8000.8000','--loglevel=WARNING']),
            ('planner',[sys.executable,'-m','server.jobs.dispatch.service'])):
            log=(STATE/(label+'.log')).open('wb');logs.append(log)
            processes.append(subprocess.Popen(command,cwd=SOURCE,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT))
        from server.jobs.repository.sqlite import JobRepository
        repository=JobRepository()
        wait_for(lambda: repository.worker_target_online('source-8000',8000),timeout=90,children=processes)
        report['pending_operation']='workspace_creation'
        _,created=json_request('/api/test-authoring/workspaces',token,method='POST',payload={
            'title':'isolated synthetic numeric research','factors':payload['factors']})
        workspace=created['workspace']
        from server.services.research_configurations import SCHEMA_VERSION
        configuration={'schema_version':SCHEMA_VERSION,'shared':{'factors':payload['factors']},
            'analyses':{'factor_evaluation':{'execution':{'settings':{'input_kind':'research_columns','factor_ref':payload['factor_ref']}}}},'ui':{}}
        report['pending_operation']='configuration_update'
        _,updated=json_request('/api/test-authoring/workspaces/'+workspace['workspace_id']+'/configuration',token,
            method='PUT',payload={'expected_revision':workspace['configuration']['revision'],'payload':configuration})
        report['pending_operation']='run_submission'
        status,submitted=json_request(service_path('/api/runs'),token,method='POST',payload={
            **run_request(workspace['workspace_id'],updated['configuration']['revision'],payload)})
        if status!=202: raise ValueError('normal Manager Run submission did not return 202')
        job_id=submitted['jobs'][0]['job_id'];report['job_id']=job_id
        stage('normal_manager_run_submission')
        def completed():
            _,job=json_request(service_path('/api/jobs/'+job_id),token)
            status=job.get('status')
            if status in {'failed','canceled'}: raise RuntimeError('normal queued Job failed; inspect owned worker/Job evidence')
            return job if status=='succeeded' else None
        report['pending_operation']='job_completion'
        job=wait_for(completed,timeout=180,children=processes)
        record=repository.require(job_id,owner=owner)
        if record.owner_subject!=session['keycloak_subject'] or record.owner_issuer!=session['keycloak_issuer']:
            raise ValueError('durable Job owner differs from verified submitting identity')
        if record.result_summary.get('finite_values')!=5 or record.result_summary.get('orders')!=0 or not record.report_ref:
            raise ValueError('native Job result or centrally published report reference differs')
        stage('amqp_rust_job_and_central_publication')
        for process in reversed(processes): stop(process)
        if any(p.poll() is None for p in processes): raise ValueError('worker/planner not stopped')
        artifacts={};roots=set()
        from server.jobs.artifacts import artifact_root
        root=artifact_root()
        for row in repository.list_artifacts(job_id=job_id,owner=owner):
            if row.get('artifact_role','output')!='output' or row.get('state')!='active': continue
            path=root/row['relative_path'];artifacts[path.name]=row['content_hash'];roots.add(path.parent)
        if len(roots)!=1 or not artifacts: raise ValueError('unexpected bounded output layout')
        former=roots.pop()
        evidence=STATE/'retained-output-evidence'
        former.rename(evidence)
        write('producer-complete.json',dict(pid=os.getpid(),worker_pid=processes[0].pid,job_id=job_id,
            report_ref=record.report_ref,subject=session['keycloak_subject'],owner=owner,artifacts=artifacts,former_output_root=str(former),
            orders=0,finite_values=5))
        wait_for(lambda:(STATE/'couch-restarted.json').is_file(),timeout=90)
        wait_for(lambda:request(COUCH+'/',basic=True),timeout=90)
        reader_log=(STATE/'reader.log').open('wb');logs.append(reader_log)
        report['pending_operation']='independent_central_read'
        reader_process=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--reader'],
            cwd=SOURCE,env=os.environ.copy(),stdout=reader_log,stderr=subprocess.STDOUT)
        processes.append(reader_process)
        code=reader_process.wait(timeout=90)
        if code:
            if (STATE/'reader-error.json').is_file():report['reader_error']=json.loads((STATE/'reader-error.json').read_text())
            raise RuntimeError('independent authenticated central read failed; inspect owned reader log')
        readback=json.loads((STATE/'reader.json').read_text())
        if readback['pid'] in {os.getpid(),processes[0].pid}: raise ValueError('independent reader PID differs contract')
        stage('independent_owner_read_after_couch_restart_without_local_outputs')
        report.update(status='passed',pending_operation=None,actual_manager_http_runs=True,actual_amqp=True,actual_rust=True,
            actual_keycloak=True,actual_couchdb=True,worker_stopped_before_read=True,reader=readback,
            finite_values=5,report_ref=record.report_ref,controller_pid=os.getpid(),worker_pid=processes[0].pid)
    except Exception as exc:
        report['error_type']=type(exc).__name__
        if isinstance(exc,urllib.error.HTTPError):
            report['http_status']=exc.code
            report['http_path']=urlsplit(exc.url).path
            report['http_diagnostic']=getattr(exc,'safe_diagnostic',{'category':'unclassified_http_error'})
        # Credentials/tokens/provider response bodies never enter the public receipt.
        raise
    finally:
        for process in reversed(processes): stop(process)
        if state is not None: state.stop(SOURCE,force=True)
        if http is not None: http.shutdown();http.server_close()
        for log in logs: log.close()
        report['memory_peak_bytes']=int(Path('/sys/fs/cgroup/memory.peak').read_text())
        report['memory_max_bytes']=int(Path('/sys/fs/cgroup/memory.max').read_text())
        report['memory_swap_max_bytes']=int(Path('/sys/fs/cgroup/memory.swap.max').read_text())
        report['memory_swap_current_bytes']=int(Path('/sys/fs/cgroup/memory.swap.current').read_text())
        report['memory_events']={key:int(value) for key,value in (line.split() for line in Path('/sys/fs/cgroup/memory.events').read_text().splitlines())}
        write('managed-job.json',report)


if __name__=='__main__':
    main()
