"""No Docker needed: native synthetic fixture, identity and resource guards."""
from pathlib import Path
import pytest
from tests.benchmarks.run_leomax_queue_job import admit, rabbit_command, probe_command, CAP, RESERVE, ORIGINAL_FREE, ORIGINAL_LOCAL, IMAGE


def test_original_cumulative_budget_is_never_rebased():
    assert admit(ORIGINAL_FREE, ORIGINAL_LOCAL) == ORIGINAL_LOCAL
    with pytest.raises(ValueError): admit(ORIGINAL_FREE-(CAP-RESERVE), ORIGINAL_LOCAL)
    with pytest.raises(ValueError): admit(ORIGINAL_FREE, ORIGINAL_LOCAL-1)
    with pytest.raises(ValueError): admit(ORIGINAL_FREE-3*1024**3, ORIGINAL_LOCAL, 1024**3)


def test_loopback_namespace_and_bounded_commands_do_not_create_networks_or_ports():
    rabbit = rabbit_command('owned-rabbit',100,101)
    probe = probe_command('owned-probe','owned-rabbit',Path('C:/Acceptance/package'),Path('C:/Acceptance/result'))
    assert '--network=none' in rabbit
    assert '--network=container:owned-rabbit' in probe
    for command in (rabbit,probe):
        assert '--pull=never' in command and '--read-only' in command
        assert not any(arg in {'-p','--publish','--privileged'} for arg in command)
    assert '--memory=512m' in rabbit and '--memory-swap=512m' in rabbit
    assert '--memory=1024m' in probe and '--memory-swap=1024m' in probe
    assert IMAGE in probe
    assert '--entrypoint=python' in probe


def test_queue_fixture_runs_actual_frozen_alpha_plan_without_futures(tmp_path, monkeypatch):
    from sources import registry
    monkeypatch.setattr(registry,'BUNDLE_ROOT',registry.BUNDLE_ROOT)
    monkeypatch.setattr(registry,'_INVENTORY',registry._INVENTORY)
    monkeypatch.setattr(registry,'_MODULES',registry._MODULES)
    monkeypatch.syspath_prepend(str(tmp_path))
    from tests.benchmarks.leomax_queue_job_probe import synthetic_source
    from tests.benchmarks.verify_declared_research_job import factor_payload
    from server.jobs.factor_analysis.research_columns import run_columns, plan_columns
    selection=synthetic_source(tmp_path)
    payload=factor_payload(selection,tmp_path)
    assert plan_columns(payload)[0]['input_kind']=='research_columns'
    result=run_columns(payload,include_series=True)
    assert result['finite_values']==5 and result['orders']==0
    assert len(result['factor_series']['series'])==3


def test_resolver_import_does_not_require_futures_catalog_in_fresh_process(tmp_path):
    import subprocess,sys
    code='''import importlib.abc,sys
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,*args):
        if fullname in {'server.services.product_tree','sources.LocalCNFutures.CNFutures'}:
            raise AssertionError('unrelated futures catalog imported')
sys.meta_path.insert(0,Guard())
import server.services.factor_inputs.resolver
import server.jobs.dispatch.research_runners
'''
    result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr


def test_package_contains_only_reviewed_code_and_reproducible_import_mapping(tmp_path):
    import hashlib,json,tarfile
    from tests.benchmarks.package_leomax_queue_job import package,MODULES
    root=Path(__file__).resolve().parents[2]
    receipt=package(root,tmp_path/'package')
    assert receipt['bytes']<256*1024
    manifest=json.loads((tmp_path/'package/manifest.json').read_text())
    assert manifest['private_data'] is False and manifest['native_build'] is False
    for relative,digest in manifest['files'].items():
        assert hashlib.sha256((tmp_path/'package'/relative).read_bytes()).hexdigest()==digest
    mapping=json.loads((tmp_path/'package/modules.json').read_text())
    assert mapping['traderesearch_data.research']=='overlay/traderesearch_data/research/__init__.py'
    assert len(mapping)==len(MODULES)
    with tarfile.open(receipt['archive']) as archive:
        assert all(not m.name.startswith('/') and '..' not in Path(m.name).parts for m in archive.getmembers())
        assert not any(m.name.endswith(('.whl','.parquet','.sqlite')) for m in archive.getmembers())


def test_finished_job_and_artifacts_are_readable_in_a_fresh_process(tmp_path):
    import hashlib,json,os,subprocess,sys
    from server.jobs.models import JobRecord
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.states import JobStatus
    repository=JobRepository(tmp_path/'jobs.sqlite')
    repository.create(JobRecord(job_id='isolated-queue-factor',run_id='r',owner='owner',
        owner_issuer='urn:isolated-test',owner_subject='synthetic',workspace_id='w',
        kind='factor_evaluation',status=JobStatus.SUBMITTED))
    for status in (JobStatus.QUEUED,JobStatus.RUNNING):
        repository.transition('isolated-queue-factor',status)
    repository.transition('isolated-queue-factor',JobStatus.SUCCEEDED,result_summary={'finite_values':5})
    directory=tmp_path/'artifacts'/'isolated-queue-factor';directory.mkdir(parents=True)
    for name in ('factor_series_data.json','factor_series_receipt.json'):
        (directory/name).write_text(json.dumps({'synthetic':True}))
    code=f'''from pathlib import Path
import json
from tests.benchmarks.leomax_queue_job_probe import readback
print(json.dumps(readback(Path({str(tmp_path)!r}))))
'''
    process=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=20)
    assert process.returncode==0,process.stderr
    value=json.loads(process.stdout)
    assert value['reader_pid']!=os.getpid() and value['finite_values']==5
    assert value['artifacts']=={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()}


def test_actual_container_limits_are_verified_before_start():
    from tests.benchmarks.run_leomax_queue_job import validate_container_limits
    rabbit=dict(Memory=512*1024**2,MemorySwap=512*1024**2,NanoCpus=500_000_000,
                NetworkMode='none',ReadonlyRootfs=True,Privileged=False,PortBindings={},PidsLimit=128)
    probe={**rabbit,'Memory':1024**3,'MemorySwap':1024**3,'NanoCpus':1_400_000_000,
           'NetworkMode':'container:owned-rabbit-id'}
    assert validate_container_limits(rabbit,'rabbit')['NetworkMode']=='none'
    assert validate_container_limits(probe,'probe','owned-rabbit','owned-rabbit-id')['Memory']==1024**3
    for field,value in [('Memory',0),('MemorySwap',-1),('NanoCpus',2_000_000_000),
                        ('NetworkMode','bridge'),('ReadonlyRootfs',False),('Privileged',True),('PidsLimit',-1),
                        ('PortBindings',{'8080/tcp':[{'HostPort':'8080'}]})]:
        with pytest.raises(ValueError,match='before start'):
            validate_container_limits({**probe,field:value},'probe','owned-rabbit','owned-rabbit-id')


@pytest.mark.parametrize('uid,gid', [(100,101),(999,999),(1001,1002)])
def test_broker_account_and_private_mounts_follow_verified_image(uid,gid):
    from tests.benchmarks.run_leomax_queue_job import parse_rabbit_identity, validate_rabbit_ownership
    assert parse_rabbit_identity(f'{uid}\n{gid}\n') == (uid,gid)
    command=rabbit_command('owned',uid,gid)
    assert f'--user={uid}:{gid}' in command and '--cap-drop=ALL' in command
    mounts=dict(command[i+1].split(':',1) for i,arg in enumerate(command) if arg=='--tmpfs')
    assert mounts['/var/lib/rabbitmq']==f'rw,size=64m,uid={uid},gid={gid},mode=0700'
    assert 'HOME=/var/lib/rabbitmq' in command
    inspected={'Config':{'User':f'{uid}:{gid}'},'HostConfig':{'Tmpfs':mounts,'CapDrop':['ALL']}}
    validate_rabbit_ownership(inspected,uid,gid)
    for changed in ({**inspected,'Config':{'User':'0:0'}},
                    {**inspected,'HostConfig':{**inspected['HostConfig'],'Tmpfs':{**mounts,'/var/lib/rabbitmq':'rw,mode=0777'}}}):
        with pytest.raises(ValueError,match='ownership differs before start'):
            validate_rabbit_ownership(changed,uid,gid)


@pytest.mark.parametrize('output', ['0\n0','100\n0','rabbitmq\n100','100\n100\nextra','100','-1\n100'])
def test_unknown_or_root_broker_identity_is_rejected(output):
    from tests.benchmarks.run_leomax_queue_job import parse_rabbit_identity
    with pytest.raises(ValueError): parse_rabbit_identity(output)


def test_image_account_lookup_has_no_broker_or_writable_mounts():
    from tests.benchmarks.run_leomax_queue_job import rabbit_identity_command
    command=rabbit_identity_command('owned')
    for boundary in ('--read-only','--network=none','--pull=never','--memory=32m','--memory-swap=32m','--user=65534:65534','--cap-drop=ALL'):
        assert boundary in command
    assert '--tmpfs' not in command and '--mount' not in command
    assert command[-1]=='id -u rabbitmq; id -g rabbitmq'


def test_exited_broker_fails_before_ping_or_sleep():
    import json
    from tests.benchmarks.run_leomax_queue_job import wait_rabbit_ready
    calls=[]
    def docker(*args):
        calls.append(args)
        assert args==('inspect','owned')
        return json.dumps([{'State':{'Running':False,'ExitCode':1,'OOMKilled':False}}])
    def no_sleep(_): raise AssertionError('exited broker must fail immediately')
    with pytest.raises(RuntimeError,match='exited before readiness.*exit=1'):
        wait_rabbit_ready(docker,'owned',lambda:None,clock=lambda:0,sleep=no_sleep)
    assert calls==[('inspect','owned')]


def test_live_broker_retries_diagnostics_then_becomes_ready():
    import json,subprocess
    from tests.benchmarks.run_leomax_queue_job import wait_rabbit_ready
    attempts=[];sleeps=[]
    def docker(*args):
        if args[0]=='inspect': return json.dumps([{'State':{'Running':True,'OOMKilled':False}}])
        attempts.append(args)
        if len(attempts)==1: raise subprocess.CalledProcessError(1,args)
        return 'Ping succeeded'
    wait_rabbit_ready(docker,'owned',lambda:None,clock=lambda:0,sleep=sleeps.append)
    assert [call[6] for call in attempts]==['check_running','check_running','check_port_listener','listeners']
    assert all('ping' not in call for call in attempts)
    assert sleeps==[1]


def test_node_application_is_insufficient_until_amqp_listener_is_ready():
    import json,subprocess
    from tests.benchmarks.run_leomax_queue_job import wait_rabbit_ready
    checks=[];sleeps=[]
    def docker(*args):
        if args[0]=='inspect': return json.dumps([{'State':{'Running':True,'OOMKilled':False}}])
        command=args[6];checks.append(command)
        if checks==['check_running','check_port_listener']:
            raise subprocess.CalledProcessError(1,args)
        return 'Interface: [::], port: 5672, protocol: amqp'
    result=wait_rabbit_ready(docker,'owned',lambda:None,clock=lambda:0,sleep=sleeps.append)
    assert checks==['check_running','check_port_listener','check_running','check_port_listener','listeners']
    assert result['port']==5672 and not result['authenticated_amqp'] and sleeps==[1]


def test_authenticated_readiness_retries_transport_then_opens_channel_and_closes():
    from tests.benchmarks.leomax_queue_job_probe import wait_authenticated_amqp
    calls=[];events=[];now=[0.]
    class Connection:
        def __init__(self,url,**kwargs): calls.append(kwargs)
        def __enter__(self): return self
        def __exit__(self,*args): events.append('connection-closed')
        def ensure_connection(self,**kwargs):
            assert kwargs['max_retries']==0 and kwargs['reraise_as_library_errors'] is False
            if len(calls)==1: raise ConnectionRefusedError()
        def channel(self): events.append('channel-opened');return self
        def close(self): events.append('channel-closed')
    def sleep(seconds): now[0]+=seconds
    result=wait_authenticated_amqp('synthetic-only',connection_factory=Connection,clock=lambda:now[0],sleep=sleep)
    assert result['authenticated'] and result['channel_opened'] and result['attempts']==2
    assert result['last_transient_error']=='ConnectionRefusedError'
    assert events==['connection-closed','channel-opened','channel-closed','connection-closed']
    assert all(0<call['connect_timeout']<=3 for call in calls)
    assert calls[-1]['transport_options']=={'read_timeout':3,'write_timeout':3}


def test_authenticated_readiness_authentication_error_is_immediate():
    from amqp.exceptions import AccessRefused
    from tests.benchmarks.leomax_queue_job_probe import wait_authenticated_amqp
    calls=[]
    class Connection:
        def __init__(self,*args,**kwargs): calls.append(1)
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def ensure_connection(self,**kwargs): raise AccessRefused('denied')
    def no_sleep(_): raise AssertionError('invalid authentication must not retry')
    with pytest.raises(AccessRefused):
        wait_authenticated_amqp('synthetic-only',connection_factory=Connection,clock=lambda:0,sleep=no_sleep)
    assert calls==[1]


def test_authenticated_readiness_is_bounded_when_transport_never_starts():
    from tests.benchmarks.leomax_queue_job_probe import wait_authenticated_amqp
    now=[0.]
    class Connection:
        def __init__(self,*args,**kwargs): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def ensure_connection(self,**kwargs): raise ConnectionRefusedError()
    def sleep(seconds): now[0]+=seconds
    with pytest.raises(TimeoutError,match='authenticated AMQP readiness timeout'):
        wait_authenticated_amqp('synthetic-only',timeout=1,connection_factory=Connection,clock=lambda:now[0],sleep=sleep)
    assert now[0]==1


def test_manager_import_has_no_implicit_local_futures_installation():
    import subprocess,sys
    code='''import importlib.abc,sys
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,*args):
        if fullname=='sources.LocalCNFutures.CNFutures':
            raise AssertionError('Manager startup loaded an unselected futures source')
sys.meta_path.insert(0,Guard())
import server.manager.runtime
'''
    result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
