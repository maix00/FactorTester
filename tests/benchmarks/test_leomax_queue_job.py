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
    rabbit = rabbit_command('owned-rabbit')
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
