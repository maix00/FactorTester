"""Focused offline contracts: not a substitute for the real Linux whole-chain run."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import pytest
from tests.benchmarks import managed_job_containers as c
from tests.benchmarks import run_leomax_managed_job as runner
from tests.benchmarks.managed_job_probe import environment


def test_simultaneous_resources_fit_original_total_and_share_only_loopback():
    roles=('keycloak','rabbit','couch','runtime','monitor')
    assert sum(c.ROLES[r][0] for r in roles)==5664<=5808
    assert sum(c.ROLES[r][1] for r in roles)==2_000_000_000
    commands=[c.keycloak_command('kc',Path('packet')),c.rabbit_command('rm','anchor',999,999),
        c.couch_command('db','anchor',Path('packet'),Path('state'),5984,5984),
        c.runtime_command('run','anchor',Path('packet'),Path('state'))]
    assert '--network=none' in commands[0]
    for command in commands:
        assert command[0]=='create' and '--pull=never' in command and '--read-only' in command
        assert '--cap-drop=ALL' in command
        assert not any(x.startswith(('--publish','--privileged','--network=host')) for x in command)
    assert all('--network=container:anchor' in command for command in commands[1:])
    couch=commands[2]
    assert 'nofile=65536:65536' in couch
    assert 'dst=/opt/couchdb/data' in ' '.join(couch)
    assert 'COUCHDB_ARGS_FILE' in couch[-1] and 'exec /opt/couchdb/bin/couchdb' in couch[-1]
    assert '-setcookie' in couch[-1] and 'cat /opt/couchdb/data/erlang-cookie' in couch[-1]
    subprocess.run(['/bin/sh','-n','-c',couch[-1]],check=True)


def inspected(role):
    memory,cpu,pids=c.ROLES[role]
    return {'Image':'image','Config':{'User':'5984:5984'},'Mounts':[],
        'HostConfig':{'Memory':memory*1024**2,'MemorySwap':memory*1024**2,'NanoCpus':cpu,
            'PidsLimit':pids,'ReadonlyRootfs':True,'Privileged':False,'NetworkMode':'container:anchor',
            'PortBindings':{},'CapDrop':['ALL'],'SecurityOpt':['no-new-privileges'],
            'Ulimits':[{'Name':'nofile','Hard':65536,'Soft':65536}]}}


def test_effective_inspection_fails_before_start_on_different_resources():
    original=inspected('couch')
    c.validate(original,'couch',anchor_id='anchor',expected_image='image',expected_user='5984:5984')
    for key,value in [('MemorySwap',-1),('ReadonlyRootfs',False),('NetworkMode','bridge'),('PortBindings',{'5984/tcp':[]}),('Ulimits',[])]:
        changed=copy.deepcopy(original);changed['HostConfig'][key]=value
        with pytest.raises(ValueError): c.validate(changed,'couch',anchor_id='anchor',expected_image='image')


def test_original_peak_and_reserve_admission_never_reset():
    assert runner.admit(runner.ORIGINAL_FREE,runner.ORIGINAL_LOCAL,runner.HISTORICAL_PEAK,runner.PROSPECTIVE)==runner.ORIGINAL_LOCAL
    with pytest.raises(ValueError): runner.admit(runner.ORIGINAL_FREE,runner.ORIGINAL_LOCAL,0)
    with pytest.raises(ValueError): runner.admit(runner.ORIGINAL_FREE,runner.CAP-runner.RESERVE,runner.HISTORICAL_PEAK,1)
    with pytest.raises(ValueError): runner.admit(runner.RESERVE-1,runner.ORIGINAL_LOCAL,runner.HISTORICAL_PEAK)


def test_runtime_uses_real_internal_identity_and_independent_storage_roots():
    env=environment('a'*40)
    assert env['FACTORTESTER_PUBLIC_SERVER']=='0'
    assert env['TR_MANAGER_ENDPOINT']==''
    assert env['TRADERESEARCH_COUCHDB_AUTHORITY']=='1'
    assert env['GTHT_JOB_ARTIFACT_ROOT']=='/shared-cache/data/job-results'
    assert env['DERIVED_ARTIFACT_AUTO_ENSURE']=='0'
    assert env['FACTORTESTER_JOB_DB']=='/shared-cache/jobs.sqlite'
    assert env['TRADERESEARCH_KEYCLOAK_ADMIN_CLIENT_ID']!=env['TR_USER_OIDC_CLIENT_ID']


def test_packet_checksum_covers_nested_manifests_and_rejects_extra_file(tmp_path):
    source=tmp_path/'source/product_docs';source.mkdir(parents=True)
    (source/'manifest.json').write_text('{}')
    manifest={'files':{'source/product_docs/manifest.json':hashlib.sha256(b'{}').hexdigest()},'production_registration':False}
    (tmp_path/'manifest.json').write_text(json.dumps(manifest))
    digest=runner.hash_file(tmp_path/'manifest.json')
    runner.verify_packet(tmp_path,digest)
    (tmp_path/'extra.py').write_text('unsealed')
    with pytest.raises(ValueError,match='file set'): runner.verify_packet(tmp_path,digest)


def test_complete_tree_accounting_does_not_ignore_symlinks(tmp_path):
    (tmp_path/'a').write_bytes(b'123')
    assert runner.tree_bytes(tmp_path)==3
    (tmp_path/'bad').symlink_to(tmp_path/'a')
    with pytest.raises(ValueError,match='symbolic'): runner.tree_bytes(tmp_path)


def test_installed_synthetic_bundle_runs_existing_alpha_native_column_path(tmp_path,monkeypatch):
    from tests.benchmarks.managed_job_source import install
    from tests.benchmarks.verify_declared_research_job import factor_payload
    from sources import registry
    from server.jobs.factor_analysis.research_columns import run_columns
    monkeypatch.setattr(registry,'BUNDLE_ROOT',tmp_path/'inventory')
    monkeypatch.setattr(registry,'_INVENTORY',None)
    monkeypatch.setattr(registry,'_MODULES',())
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        selection=install(tmp_path,'isolated-owner')
        payload=factor_payload(selection,tmp_path)
        result=run_columns(payload,include_series=True)
        assert result['finite_values']==5 and result['orders']==0
        assert result['historical_availability_claimed'] is False
        assert len(result['factor_series']['series'])==3
    finally:
        import sys
        sys.modules.pop('managed_fixture_reader',None)


def test_central_read_uses_real_serialized_report_identity_and_frozen_manifest():
    from server.jobs.storage.couchdb_reports import JobTestReportDocument
    from tests.benchmarks.managed_job_probe import verify_central_manifest
    digest=hashlib.sha256(b'{}').hexdigest()
    stored=JobTestReportDocument('report:job:1','job','owner',metadata={'owner_issuer':'urn:fixture'},
        attachments={'values.json':digest+'.json'},keycloak_resource_id='fixture-resource').to_doc()
    expected={'report_ref':'report:job:1','owner':'owner','artifacts':{'values.json':digest}}
    listing={'attachments':[{'name':digest+'.json'}]}
    verify_central_manifest({'document':stored},listing,expected,{'keycloak_issuer':'urn:fixture'})
    stored['attachments']['values.json']='0'*64+'.json'
    with pytest.raises(ValueError,match='manifest differs'):
        verify_central_manifest({'document':stored},listing,expected,{'keycloak_issuer':'urn:fixture'})



def test_actual_sealed_image_admission_receipts_match_producer_contract_readonly(monkeypatch):
    monkeypatch.setattr(subprocess,'run',lambda *a,**k:pytest.fail('receipt preflight must not invoke Docker or other commands'))
    root=Path(__file__).parent/'fixtures/managed-image-admissions'
    paths=(root/'queue.json',root/'couch.json')
    before=[runner.hash_file(path) for path in paths]
    images,couch,peak=runner.verify_admissions(*paths)
    assert images['status']=='images-verified'
    assert couch['status']=='image-verified'
    assert images['operation']=='queue-image-admission-only'
    assert couch['operation']=='couchdb-image-admission-only'
    assert peak==3877536386
    assert before==[runner.IMAGES_SHA,runner.COUCH_SHA]
    assert before==[runner.hash_file(path) for path in paths]



def test_changed_receipt_bytes_do_not_pass_preflight(tmp_path):
    root=Path(__file__).parent/'fixtures/managed-image-admissions'
    changed=tmp_path/'queue.json'
    changed.write_bytes((root/'queue.json').read_bytes()+b'\n')
    with pytest.raises(ValueError,match='checksum differs'):
        runner.verify_admissions(changed,root/'couch.json')


def test_runner_entry_does_not_import_or_write_packet_modules_before_verification(tmp_path):
    import sys
    path=tmp_path/'run_leomax_managed_job.py'
    path.write_bytes(Path(runner.__file__).read_bytes())
    result=subprocess.run([sys.executable,str(path),'--help'],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stderr
    assert '--packet-root' in result.stdout and '--preflight-only' in result.stdout
    assert list(tmp_path.iterdir())==[path]


def test_patch_packet_contains_no_duplicate_application_payload(tmp_path):
    import tarfile
    from tests.benchmarks.package_leomax_managed_runner_patch import package,BASE_MANIFEST
    root=Path(__file__).resolve().parents[2]
    output=tmp_path/'patch'
    result=package(root,output,require_clean=False)
    manifest=json.loads((output/'manifest.json').read_text())
    assert manifest['base_packet_manifest_sha256']==BASE_MANIFEST
    assert manifest['application_payload_changed'] is False
    assert set(manifest['files'])=={'run_leomax_managed_job.py','RUN.md'}
    assert result['expanded_bytes']<64*1024
    assert result['runner_sha256']==runner.hash_file(output/'run_leomax_managed_job.py')
    with tarfile.open(result['archive'],'r:gz') as archive:
        assert {p.name for p in archive.getmembers()}=={'run_leomax_managed_job.py','RUN.md','manifest.json'}
        assert all(p.isfile() for p in archive.getmembers())
    with pytest.raises(ValueError,match='fresh sibling'): package(root,output,require_clean=False)


def test_single_node_couch_configuration_and_authenticated_system_db_setup():
    import configparser
    from tests.benchmarks.managed_job_probe import initialize_couch
    config=configparser.ConfigParser();config.read_string(c.COUCH_CONFIG)
    assert dict(config['cluster'])=={'n':'1','q':'1'}
    assert config['couchdb']['single_node']=='true'
    assert not {'n','q'}.intersection(config['couchdb'])
    calls=[]
    def normal_http(url,**kwargs):
        calls.append((url,kwargs))
        assert kwargs['basic'] is True
        if '/_config/cluster/' in url: return 200,b'"1"'
        if kwargs.get('method')=='PUT': return 201,b'{}'
        return 200,json.dumps({'db_name':url.rsplit('/',1)[-1],'cluster':{'n':1,'q':1}}).encode()
    receipt=initialize_couch(normal_http)
    assert set(receipt)=={'_users','_replicator','_global_changes','tr443_acceptance'}
    creates=[url for url,kw in calls if kw.get('method')=='PUT' and not url.endswith('_security')]
    assert all(url.endswith('?n=1&q=1') for url in creates) and len(creates)==4
    assert calls[-1][1]['payload']['members']=={'names':['isolated-backend'],'roles':[]}


def test_service_delta_is_readonly_and_preserves_base_source_and_reader_path(tmp_path,monkeypatch):
    from tests.benchmarks.package_leomax_service_fix import package
    from tests.benchmarks.managed_job_probe import environment
    root=Path(__file__).resolve().parents[2]
    output=tmp_path/'delta'
    result=package(root,output,require_clean=False)
    manifest=json.loads((output/'manifest.json').read_text())
    assert set(manifest['files'])==runner.SERVICE_PATCH_FILES
    assert result['expanded_bytes']<512*1024
    assert manifest['application_payload_changed'] is True
    assert sorted(p.relative_to(output/'source').as_posix() for p in (output/'source').rglob('*.py'))==sorted(runner.SOURCE_PATCHES)
    for path in runner.SOURCE_PATCHES:
        assert (root/path).is_file()
        assert (output/'source'/path).read_bytes()==(root/path).read_bytes()
    command=c.runtime_command('runtime','anchor',Path('base'),Path('state'),output)
    assert 'dst=/shared-cache/service-patch,readonly' in ' '.join(command)
    for path in runner.SOURCE_PATCHES:
        assert f'dst=/data-io/source/{path},readonly' in ' '.join(command)
    assert command[-1]=='/shared-cache/service-patch/managed_job_probe.py'
    assert next(i for i,v in enumerate(command) if 'dst=/shared-cache,readonly' not in v and v.endswith('dst=/shared-cache')) < next(i for i,v in enumerate(command) if 'dst=/shared-cache/service-patch,readonly' in v)
    assert '--read-only' in command and '--network=container:anchor' in command
    monkeypatch.setenv('TR_ISOLATED_SERVICE_PATCH_ROOT','/shared-cache/service-patch')
    assert '/data-io/source:/shared-cache/service-patch:/data-io:' in environment('a'*40)['PYTHONPATH']


def test_single_node_system_db_existing_is_verified_and_app_db_is_fresh():
    import urllib.error
    from tests.benchmarks.managed_job_probe import initialize_couch
    def http(url,**kwargs):
        if '/_config/' in url:return 200,b'"1"'
        if kwargs.get('method')=='PUT':raise urllib.error.HTTPError(url,412,'exists',{},None)
        return 200,json.dumps({'db_name':url.rsplit('/',1)[-1],'cluster':{'n':1,'q':1}}).encode()
    with pytest.raises(urllib.error.HTTPError) as error:initialize_couch(http)
    assert '/tr443_acceptance?' in error.value.url


def test_service_delta_requires_real_failure_and_inherits_actual_peak(tmp_path):
    from tests.benchmarks.package_leomax_service_fix import package
    from tests.benchmarks.package_leomax_managed_runner_patch import BASE_MANIFEST
    previous=Path(__file__).parent/'fixtures/managed-image-admissions/report-read-failure.json'
    before=runner.hash_file(previous)
    output=tmp_path/'delta'
    result=package(Path(__file__).resolve().parents[2],output,require_clean=False)
    _,peak=runner.verify_service_patch(output,result['manifest_sha256'],BASE_MANIFEST,previous)
    assert peak==3899401913 and runner.hash_file(previous)==before==runner.SERVICE_FAILURE_SHA
    assert runner.admit(runner.ORIGINAL_FREE,runner.ORIGINAL_LOCAL,peak,runner.PROSPECTIVE)==runner.ORIGINAL_LOCAL
    assert peak+runner.PROSPECTIVE < runner.CAP-runner.RESERVE


def test_backend_readiness_waits_for_published_port_then_normal_owner_list(monkeypatch):
    from tests.benchmarks import managed_job_probe as probe
    calls=[];ports=iter(([],[8000]))
    def http(path,token):
        calls.append(path)
        if path=='/api/jobs/ports':return 200,{'ports':next(ports)}
        assert path=='/api/jobs?port=8000&server_id=isolated-manager&scope=mine'
        return 200,{'success':True,'jobs':[]}
    monkeypatch.setattr(probe,'json_request',http)
    monkeypatch.setattr(probe.time,'sleep',lambda _:None)
    result=probe.await_selected_service('unit-fixture-token',running=lambda:True)
    assert calls[:2]==['/api/jobs/ports','/api/jobs/ports']
    assert len(calls)==3 and result['job_list_http_status']==200 and result['server_id']=='isolated-manager'


def test_diagnostic_categories_never_retain_response_text_or_unknown_fields():
    from tests.benchmarks.managed_job_probe import http_error_diagnostic
    body=json.dumps({'error':'port is not an active service published by this server','details':'private test marker'}).encode()
    diagnostic=http_error_diagnostic(400,'http://127.0.0.1/api/jobs?private=query','GET',body)
    assert diagnostic['category']=='selected_service_not_published'
    assert diagnostic['path']=='/api/jobs'
    assert 'private' not in json.dumps(diagnostic)
    unknown=http_error_diagnostic(400,'http://127.0.0.1/api/jobs','GET',b'{"error":{"message":"private marker"}}')
    assert unknown['category']=='unclassified_json_error' and 'private' not in json.dumps(unknown)


def test_request_attaches_only_bounded_safe_diagnostic(monkeypatch):
    import io,urllib.error
    from tests.benchmarks import managed_job_probe as probe
    def failing(*a,**k):raise urllib.error.HTTPError('http://127.0.0.1/api/jobs',400,'Bad Request',{},
        io.BytesIO(b'{"error":"port is not an active service published by this server","secret":"private marker"}'))
    monkeypatch.setattr(probe.urllib.request,'urlopen',failing)
    with pytest.raises(urllib.error.HTTPError) as error:probe.request('http://127.0.0.1/api/jobs')
    assert error.value.safe_diagnostic['category']=='selected_service_not_published'
    assert 'private marker' not in json.dumps(error.value.safe_diagnostic)


def test_synthetic_run_uses_normal_explicit_transient_source_upload():
    from tests.benchmarks.managed_job_probe import run_request
    from server.services.transient_factor_sources import validate_entries
    payload={'factors':[{'identity':{'family_alias':'Observed'},'source_code':'class Observed: pass'}]}
    request=run_request('workspace',2,payload)
    entries=validate_entries(request['transient_factor_sources'])
    assert entries[0]['factor_id']=='Observed' and entries[0]['source_code']=='class Observed: pass'
    assert request['workspace_id']=='workspace' and request['output_requests']==['factor_series_values']
