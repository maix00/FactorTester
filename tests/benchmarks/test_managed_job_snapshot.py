"""Source packaging and declarative identity contracts, without live services."""
import json
from pathlib import Path
import pytest
from tests.benchmarks.managed_job_realm import CLIENT, DIRECTORY_CLIENT, DIRECTORY_ROLES, SCOPES, definition
from tests.benchmarks.managed_job_snapshot import snapshot, MAX_SOURCE_BYTES

ROOT = Path(__file__).resolve().parents[2]


def test_realm_uses_platform_claims_and_least_privilege_directory():
    from server.identity.keycloak_profile import CLAIM_ATTRIBUTES, identity_mappers
    from server.identity.realm_groups import organization_group_path
    from tests.benchmarks.managed_job_realm import ORG
    realm = definition()
    clients = {c['clientId']: c for c in realm['clients']}
    user = clients[CLIENT]
    assert all(m in user['protocolMappers'] for m in identity_mappers(CLIENT))
    assert user['authorizationSettings']['policyEnforcementMode'] == 'ENFORCING'
    assert {s['name'] for s in user['authorizationSettings']['scopes']} == set(SCOPES)
    assert realm['users'][0]['groups'] == [organization_group_path(ORG)]
    for client in clients.values():
        assert client['fullScopeAllowed'] is False
        assert client['directAccessGrantsEnabled'] is False
        assert client['standardFlowEnabled'] is False
    assert realm['clientScopeMappings']['realm-management'] == [{'client': DIRECTORY_CLIENT, 'roles': list(DIRECTORY_ROLES)}]
    component, = realm['components']['org.keycloak.userprofile.UserProfileProvider']
    profile = json.loads(component['config']['kc.user.profile.config'][0])
    attrs = {a['name']: a for a in profile['attributes']}
    assert profile['unmanagedAttributePolicy'] == 'ADMIN_EDIT'
    assert {'username','email','firstName','lastName'} <= attrs.keys()
    assert not any(attrs[name].get('required') for name in ('email','firstName','lastName'))
    assert attrs['email']['validations']['email']=={}
    for name in CLAIM_ATTRIBUTES.values():
        assert attrs[name]['permissions'] == {'view': ['admin'], 'edit': ['admin']}


def test_snapshot_is_bounded_tracked_source_with_real_resources(tmp_path):
    packet = tmp_path/'packet'
    result = snapshot(ROOT, packet, data_root=str(tmp_path/'data'), database=str(tmp_path/'jobs.sqlite'))
    assert result['bytes'] < MAX_SOURCE_BYTES
    assert 100 < result['files'] < 3000
    assert (packet/'source/product_docs/manifest.json').is_file()
    assert (packet/'source/server/manager/runtime.py').is_file()
    assert not (packet/'source/vendor').exists()
    assert not (packet/'source/.env').exists()
    with pytest.raises(ValueError, match='fresh snapshot'):
        snapshot(ROOT, packet)


def test_offline_real_manager_constructor_without_market_installation(tmp_path):
    from tests.benchmarks.preflight_managed_snapshot import preflight
    packet = tmp_path/'packet'
    state = tmp_path/'state'
    result = snapshot(ROOT, packet, data_root=str(state/'data'), database=str(state/'jobs.sqlite'))
    probe = preflight(packet, state, result['source_revision'])
    assert probe.returncode == 0, probe.stderr[-4000:]
    assert json.loads(probe.stdout.splitlines()[-1])['manager_constructor'] is True
