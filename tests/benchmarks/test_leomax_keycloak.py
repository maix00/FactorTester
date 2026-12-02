"""Local contract tests only; actual Keycloak runs separately on LeoMax."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tarfile
import time
import urllib.error
import pytest
from tests.benchmarks.run_leomax_keycloak import service_command,probe_command,validate_limits,KEYCLOAK
from tests.benchmarks.leomax_keycloak_probe import realm_definition,verify_identity,BASE,REALM,AUDIENCE,CLIENT


def test_fixture_uses_only_isolated_service_accounts_no_human_password_grant():
    realm=realm_definition();client=realm['clients'][0]
    assert realm['realm']=='tr443-isolated' and not realm['registrationAllowed']
    assert client['serviceAccountsEnabled'] and not client['publicClient']
    assert not any(client[k] for k in ('standardFlowEnabled','implicitFlowEnabled','directAccessGrantsEnabled'))
    assert 'users' not in realm
    assert client['fullScopeAllowed'] is False
    assert not any('introspection-without-audience' in k for k in client.get('attributes',{}))


def test_commands_keep_image_root_and_host_network_readonly_and_bounded():
    service=service_command('owned',Path('C:/Acceptance/identity'))
    probe=probe_command('probe','owned',Path('C:/Acceptance/identity'),Path('C:/Acceptance/result'))
    assert '--network=none' in service and '--network=container:owned' in probe
    assert '--memory=2560m' in service and '--memory-swap=2560m' in service
    assert '--memory=1024m' in probe and '--memory-swap=1024m' in probe
    assert KEYCLOAK in service and '--user=1000:0' in service
    assert '--tmpfs' in service and 'cp -R /opt/keycloak /tmp/keycloak' in service[-1]
    assert '--http-host=127.0.0.1' in service[-1]
    assert any('dst=/opt/keycloak/data,readonly' in arg for arg in service)
    for command in (service,probe):
        assert '--read-only' in command and '--pull=never' in command and '--cap-drop=ALL' in command
        assert not any(arg in command for arg in ('-p','--publish','--privileged','build','pull'))
    assert 2560+1024+32<5808


def inspected_service():
    return {'Config':{'User':'1000:0'},'HostConfig':dict(Memory=2560*1024**2,MemorySwap=2560*1024**2,
        NanoCpus=1_400_000_000,PidsLimit=256,NetworkMode='none',ReadonlyRootfs=True,Privileged=False,
        PortBindings={},CapDrop=['ALL'],Tmpfs={'/tmp':'rw,exec,size=1024m,uid=1000,gid=0,mode=0700'})}


def test_effective_limits_reject_root_network_ports_swap_and_mount_drift():
    original=inspected_service();assert validate_limits(original,'service')['Memory']==2560*1024**2
    for key,value in [('MemorySwap',-1),('NetworkMode','bridge'),('ReadonlyRootfs',False),
                      ('PortBindings',{'8080/tcp':[{'HostPort':'8080'}]}),('CapDrop',[]),('Tmpfs',{})]:
        changed=deepcopy(original);changed['HostConfig'][key]=value
        with pytest.raises(ValueError): validate_limits(changed,'service')
    changed=deepcopy(original);changed['Config']['User']='0:0'
    with pytest.raises(ValueError): validate_limits(changed,'service')


def test_real_platform_verifier_uses_active_introspection_and_negative_boundaries():
    from server.identity.user_session import UserSessionVerifier
    class Client:
        def client_credentials(self): return {'access_token':'header.payload.signature'}
        def introspect(self,token):
            return dict(active=token=='header.payload.signature',iss=f'{BASE}/realms/{REALM}',aud=[AUDIENCE,CLIENT],
                        azp='isolated-probe',exp=time.time()+60,sub='actual-subject',preferred_username='service-account')
    result=verify_identity(Client(),UserSessionVerifier)
    assert result['active_introspection'] and result['tampered_token_rejected']
    assert result['wrong_issuer_rejected'] and result['wrong_audience_rejected']
    assert 'signature' not in json.dumps(result) and 'access_token' not in result


def test_discovery_wait_is_bounded_and_requires_exact_local_endpoints():
    from tests.benchmarks.leomax_keycloak_probe import discovery
    now=[0.]
    def unavailable(*args,**kwargs): raise urllib.error.URLError('not up')
    def sleep(seconds): now[0]+=seconds
    with pytest.raises(TimeoutError): discovery(timeout=1,opener=unavailable,clock=lambda:now[0],sleep=sleep)
    assert now[0]==1
    class Wrong:
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def read(self,*args): return b'{"issuer":"https://elsewhere/realms/x"}'
    with pytest.raises(ValueError,match='issuer mismatch'): discovery(opener=lambda *a,**k:Wrong())


def test_small_package_hashes_exact_production_identity_sources(tmp_path):
    from tests.benchmarks.package_leomax_keycloak import package,MODULES
    root=Path(__file__).resolve().parents[2];directory=tmp_path/'identity';receipt=package(root,directory)
    assert receipt['bytes']<192*1024
    manifest=json.loads((directory/'manifest.json').read_text())
    assert not manifest['private_data'] and not manifest['native_build']
    with tarfile.open(receipt['archive']) as archive:
        for member in archive.getmembers():
            assert not member.name.startswith('/') and '..' not in Path(member.name).parts
            assert not member.name.endswith(('.whl','.sqlite','.parquet'))
        for name,digest in manifest['files'].items():
            assert hashlib.sha256(archive.extractfile(name).read()).hexdigest()==digest
    for name in MODULES:
        assert (directory/'overlay'/name).read_bytes()==(root/name).read_bytes()


def test_resource_and_introspector_have_separate_legitimate_audience_mappers():
    client=realm_definition()['clients'][0]
    configs=[mapper['config'] for mapper in client['protocolMappers'] if mapper['protocolMapper']=='oidc-audience-mapper']
    assert len(configs)==2
    assert {c.get('included.client.audience') for c in configs}=={None,CLIENT}
    assert {c.get('included.custom.audience') for c in configs}=={None,AUDIENCE}
    assert all(not ('included.custom.audience' in c and 'included.client.audience' in c) for c in configs)
    assert all(c['access.token.claim']=='true' and c['introspection.token.claim']=='true' for c in configs)


def test_active_response_still_requires_both_declared_audiences():
    class Client:
        def client_credentials(self): return {'access_token':'header.payload.signature'}
        def introspect(self,token): return {'active':True,'aud':[AUDIENCE]}
    with pytest.raises(ValueError,match='missing declared resource/introspector audiences'):
        verify_identity(Client(),lambda *a,**k:None)
