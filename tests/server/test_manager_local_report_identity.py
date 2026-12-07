"""Positive owned-report reads retain the real backend identity/UMA gate."""
from email.message import Message
from types import SimpleNamespace
from urllib.parse import urlsplit
import pytest
from flask import Flask,jsonify
from server.manager.http import gateway
from server.manager.http.job_proxy_routes import JobProxyRoutesMixin


@pytest.mark.parametrize('prefix',['reports','job-test-reports'])
@pytest.mark.parametrize('suffix',['','/attachments','/attachments/result.json'])
def test_local_owned_report_read_preserves_backend_verified_identity_and_uma(monkeypatch,prefix,suffix):
    from server.services.manager_gateway_auth import install_manager_gateway_auth
    from server.services.session_runtime import current_user
    from server.identity import user_session,server_admission,keycloak_authorization as authz
    from server.modules.research.job_api.read_routes import _keycloak_authorization_response
    identity=dict(username='fixture-owner',keycloak_subject='fixture-subject',keycloak_issuer='https://fixture.invalid/realms/owned')
    def provider(token):
        assert token=='fixture-owned-token'
        return identity
    monkeypatch.setattr(user_session,'keycloak_session',provider)
    monkeypatch.setattr(server_admission,'server_admission',lambda verified:(verified==identity,''))
    monkeypatch.setenv('GTHT_MANAGER_CAPABILITY_TOKEN','fixture-manager-capability')
    decisions=[]
    def permitted(token,*,resource_id,scope,use_cache):
        assert (token,resource_id,scope,use_cache)==('fixture-owned-token','fixture-private-resource','read',False)
        decisions.append(resource_id);return True  # existing owner read grant, not a role/owner bypass
    monkeypatch.setattr(authz,'keycloak_authorized',permitted)
    app=Flask(__name__);app.secret_key='fixture-only';install_manager_gateway_auth(app)
    def report(ref):
        assert current_user()==identity['username']
        denied=_keycloak_authorization_response({'owner':identity['username'],'keycloak_resource_id':'fixture-private-resource'},'read','report access denied')
        return denied if denied else jsonify(success=True,fixture_owned_result=True)
    app.add_url_rule('/api/'+prefix+'/<path:ref>',view_func=report)
    class Response:
        headers=Message();headers['Content-Type']='application/json'
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):return self.body
    def loopback(request,timeout):
        with app.test_client()as client:received=client.get(urlsplit(request.full_url).path,headers=dict(request.header_items()))
        value=Response();value.status=received.status_code;value.body=received.data;return value
    monkeypatch.setattr(gateway,'urlopen',loopback)
    transport=gateway.ServiceGateway(available_ports=lambda:[8000],capability_token=lambda:'fixture-manager-capability')
    sent=[]
    class Handler(JobProxyRoutesMixin):
        headers={}
        def _session(self):return identity
        def _bearer_token(self):return 'fixture-owned-token'
        def _with_local_service_selector(self,parsed):return parsed
        def _service_route(self,parsed):return SimpleNamespace(remote=False)
        def _forwarded_service_path(self,parsed):return parsed.path
        def _send_gateway_response(self,response,**_):sent.append(response)
    handler=Handler()
    handler.state=SimpleNamespace(server_id='fixture-manager',service_ports=lambda:[8000],route_request=lambda route,**kw:transport.request(port=8000,**kw))
    assert handler._proxy_product_data_service(urlsplit('/api/'+prefix+'/report%3Afixture%3A1'+suffix+'?port=8000&server_id=fixture-manager'),method='GET')
    assert sent[0].status==200
    assert sent[0].json_object()['fixture_owned_result']is True
    assert decisions==['fixture-private-resource']


def test_normal_remote_report_route_does_not_delegate_local_token():
    captured=[]
    class Handler(JobProxyRoutesMixin):
        headers={}
        def _session(self):return {'username':'fixture-owner'}
        def _bearer_token(self):return 'fixture-local-token'
        def _with_local_service_selector(self,parsed):return parsed
        def _service_route(self,parsed):return SimpleNamespace(remote=True)
        def _forwarded_service_path(self,parsed):return parsed.path
        def _send_gateway_response(self,*args,**kwargs):pass
    handler=Handler();handler.state=SimpleNamespace(server_id='fixture-manager',route_request=lambda route,**kw:captured.append(kw))
    assert handler._proxy_product_data_service(urlsplit('/api/reports/report%3Afixture%3A1?server_id=fixture-peer'),method='GET')
    assert not captured[0].get('delegated_user_token')
