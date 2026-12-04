"""Normal Manager HTTP/OIDC flows over an isolated synthetic identity provider."""
from collections import OrderedDict
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import pytest

from server.manager import runtime as manager
from tests.keycloak_research_fixture import ResearchIdentityFixture
from tests.manager_keycloak_fixture import install_manager_identity


@pytest.fixture
def visitor_policy(monkeypatch):
    from server.identity.keycloak_visitor import KeycloakVisitorPolicyProvider
    from tests.server.test_keycloak_visitor import _Keycloak
    client = _Keycloak(['access'])
    provider = KeycloakVisitorPolicyProvider(client, issuer='https://id.example/realms/trade',
        client_id='tr-public-visitor', roles_client_id='tr-public-visitor')
    monkeypatch.setenv('TRADERESEARCH_AUTH_MODE','keycloak')
    monkeypatch.setattr('server.identity.keycloak_visitor.keycloak_visitor_policy',provider.policy)
    return client, provider


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def redirect(request):
    try:
        response = build_opener(NoRedirect()).open(request)
    except HTTPError as error:
        if error.code not in {302, 303}: raise
        error.read(); error.close()
        return error
    response.close()
    raise AssertionError('expected a normal redirect')


def manager_identity(tmp_path, monkeypatch, *, username='owner', admin=False,
                     server_id='local-feat', public=False):
    from server.identity import manager_oidc
    authority = ResearchIdentityFixture([username, 'other'])
    roles = ('public_server:login', 'admin_console:manage') if admin else ('public_server:login',)
    sessions = install_manager_identity(monkeypatch, authority, server_id=server_id,
        username=username, roles=roles)
    if public:
        monkeypatch.setenv('FACTORTESTER_PUBLIC_SERVER', '1')
        monkeypatch.setenv('FACTORTESTER_REQUIRE_LOGIN_FOR_UI', '1')
    state = manager.ManagerState(tmp_path, 'python', data_root=tmp_path,
        session_db_path=tmp_path/'manager.sqlite', server_id=server_id,
        managed_organizations=('fixture-org',))
    sessions['synthetic-token-0']['expires_in'] = 90
    fixture = SimpleNamespace(state=state, authority=authority, sessions=sessions,
        token='synthetic-token-0', exchange_token='synthetic-token-0', exchanges=[], refreshes=[],
        refresh_token='synthetic-refresh-'+tmp_path.name)
    monkeypatch.setattr(manager_oidc, '_FLOWS', OrderedDict())
    monkeypatch.setattr(manager_oidc, 'oidc_settings', lambda: {
        'issuer': authority.issuer, 'base_url':'https://identity.example',
        'backchannel_base_url':'http://identity-internal', 'realm':'isolated-research',
        'client_id':'tr-manager', 'client_secret':'synthetic-secret'})
    monkeypatch.setattr(manager_oidc, 'keycloak_session', lambda token, **_kw: sessions.get(token))
    class Client:
        def __init__(self, *_args, **_kwargs): pass
        def exchange_code(self, code, redirect_uri, *, code_verifier):
            assert code == 'one-time-code' and len(code_verifier) >= 43
            fixture.exchanges.append((redirect_uri, code_verifier))
            return {'access_token':fixture.exchange_token, 'refresh_token':fixture.refresh_token,
                    'refresh_expires_in':600}
        def refresh(self, refresh_token):
            fixture.refreshes.append(refresh_token)
            return {'access_token':fixture.exchange_token, 'refresh_token':'synthetic-rotated',
                    'expires_in':90, 'refresh_expires_in':600}
    monkeypatch.setattr(manager_oidc, 'OIDCClient', Client)
    return fixture


def sign_in(base_url, *, next_path='/app', start_path=''):
    started = redirect(base_url + (start_path or '/auth/oidc/start?'+urlencode({'next':next_path})))
    state = parse_qs(urlsplit(started.headers['Location']).query)['state'][0]
    cookie = started.headers['Set-Cookie'].split(';', 1)[0]
    return redirect(Request(base_url+'/auth/oidc/callback?'+urlencode({'state':state,'code':'one-time-code'}),
                            headers={'Cookie':cookie}))


def register_report(fixture, report_id):
    catalog = fixture.authority.catalog(fixture.state.state_root/'report-policy.sqlite')
    owner = fixture.sessions[fixture.token]['username']
    with fixture.authority.as_user(owner):
        research = catalog.create_research(owner_ref=owner, title='HTTP report', profile_ref='self')
        catalog.register_report(research['research_id'], actor=owner, report_id=report_id, profile_ref='self')
    fixture.state.research_catalog = catalog
    fixture.state.public_research.read_authorizer = catalog.can_read_publication
    fixture.state.public_research.authoring_authorizer = catalog.can_read_authoring_publication
    return fixture.state.public_research


def source_authorization(fixture):
    """The source evaluates its directory from a signed stable transfer identity."""
    from server.identity.keycloak_research_transfer import KeycloakResearchTransferAuthorization
    authority = fixture.authority
    class Directory:
        def user_by_identity_id(self, identity):
            return next((user for user in authority.users.values()
                if user['attributes']['tr_identity_id'] == [identity]), None)
    class Evaluator:
        adapter = Directory()
        def evaluate(self, identity, *, candidates):
            user = self.adapter.user_by_identity_id(identity)
            token = next(token for token, session in authority.sessions.items()
                         if session['keycloak_subject'] == user['id'])
            return {(kind, ref, scope): authority.permitted(token, resource_type=kind, resource_ref=ref, scope=scope)
                    for kind, ref, scopes in candidates for scope in scopes}
    return KeycloakResearchTransferAuthorization(fixture.state.research_catalog, evaluator_factory=Evaluator)
