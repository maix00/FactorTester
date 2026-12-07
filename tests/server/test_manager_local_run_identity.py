"""Positive loopback token delivery: unchanged verified-owner guard persists identity."""
from email.message import Message
import json
from flask import Flask,jsonify
from server.manager.http import gateway


def test_existing_gateway_token_is_verified_by_backend_and_saved_as_job_owner(tmp_path,monkeypatch):
    from server.services.manager_gateway_auth import install_manager_gateway_auth
    from server.services.session_runtime import current_user
    from server.identity import user_session,server_admission
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.models import JobRecord
    from server.jobs.states import JobStatus
    identity={'username':'fixture-user','keycloak_subject':'fixture-subject','keycloak_issuer':'https://fixture.invalid/realms/isolated'}
    def provider(token):
        assert token=='fixture-access-token'
        return identity
    monkeypatch.setattr(user_session,'keycloak_session',provider)
    monkeypatch.setattr(server_admission,'server_admission',lambda verified:(verified==identity,''))
    monkeypatch.setenv('GTHT_MANAGER_CAPABILITY_TOKEN','fixture-manager-capability')
    repository=JobRepository(tmp_path/'owned-jobs.sqlite')
    app=Flask(__name__);app.secret_key='fixture-only';install_manager_gateway_auth(app)
    @app.post('/api/runs')
    def submit():
        owner=current_user();assert owner==identity['username']
        saved=repository.create(JobRecord(job_id='positive-local-run',run_id='fixture-run',owner=owner,
            kind='factor_evaluation',workspace_id='fixture-workspace',status=JobStatus.SUBMITTED))
        return jsonify(job_id=saved.job_id),202
    class Response:
        status=202
        headers=Message();headers['Content-Type']='application/json'
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self):return self.body
    def loopback(request,timeout):
        headers=dict(request.header_items())
        assert headers['Authorization']=='Bearer fixture-access-token'
        with app.test_client()as client:
            received=client.post('/api/runs',data=request.data,headers=headers)
        assert received.status_code==202
        response=Response();response.body=received.data;return response
    monkeypatch.setattr(gateway,'urlopen',loopback)
    transport=gateway.ServiceGateway(available_ports=lambda:[8000],capability_token=lambda:'fixture-manager-capability')
    response=transport.request(port=8000,path='/api/runs',principal=identity['username'],method='POST',body=b'{}',delegated_user_token='fixture-access-token')
    assert response.status==202 and json.loads(response.body)['job_id']=='positive-local-run'
    saved=repository.require('positive-local-run',owner=identity['username'])
    assert (saved.owner_issuer,saved.owner_subject)==(identity['keycloak_issuer'],identity['keycloak_subject'])
