"""Unit seams only; live auth/storage acceptance is a separate Linux stage."""
from types import SimpleNamespace
import hashlib
import pytest
from server.jobs.dispatch.report_publication import publish_retained_outputs


def fixture(tmp_path,monkeypatch):
    monkeypatch.setenv('FACTORTESTER_COUCHDB_URL','http://isolated-couch')
    monkeypatch.setenv('TRADERESEARCH_COUCHDB_AUTHORITY','1')
    monkeypatch.setenv('GTHT_JOB_ARTIFACT_ROOT',str(tmp_path))
    monkeypatch.setattr('server.identity.user_session.oidc_settings',lambda:{'issuer':'urn:isolated'})
    path=tmp_path/'job'/'values.json';path.parent.mkdir();path.write_bytes(b'{}')
    row=dict(relative_path='job/values.json',name='values',size_bytes=2,content_hash=hashlib.sha256(b'{}').hexdigest(),
             content_type='application/json',state='active',artifact_role='output')
    class Repository:
        def list_artifacts(self,**kwargs): return [row,{**row,'artifact_role':'input','relative_path':'secret-source.py'}]
    record=SimpleNamespace(job_id='job',owner='owner',owner_subject='subject',owner_issuer='urn:isolated',attempt=1,
        kind='factor_evaluation',run_id='run',run_spec_hash='run-hash',job_spec_hash='job-hash',source_revision='source-hash')
    return Repository(),record,row


def test_only_selected_outputs_are_bound_to_actual_frozen_job_owner(tmp_path,monkeypatch):
    repo,record,row=fixture(tmp_path,monkeypatch);seen=[]
    def write(store,**kwargs): seen.append(kwargs);return SimpleNamespace(report_ref='report:job:1')
    monkeypatch.setattr('server.jobs.storage.couchdb_reports.write_report',write)
    assert publish_retained_outputs(repo,record)=='report:job:1'
    assert set(seen[0]['files'])=={'values.json'} and seen[0]['owner_subject']=='subject'
    assert seen[0]['expected_content_hashes']=={'values.json':row['content_hash']}
    assert seen[0]['metadata']['analysis_kind']=='factor_evaluation'
    assert 'engine' not in seen[0]['metadata']  # no futures/Nautilus label on a generic Job


def test_foreign_realm_or_changed_size_cannot_be_published(tmp_path,monkeypatch):
    repo,record,row=fixture(tmp_path,monkeypatch)
    record.owner_issuer='urn:foreign'
    with pytest.raises(PermissionError): publish_retained_outputs(repo,record)
    record.owner_issuer='urn:isolated';row['size_bytes']=999
    with pytest.raises(ValueError,match='size changed'): publish_retained_outputs(repo,record)


def test_local_only_mode_keeps_existing_job_behavior(tmp_path,monkeypatch):
    monkeypatch.setenv('TRADERESEARCH_COUCHDB_AUTHORITY','0')
    assert publish_retained_outputs(None,None) is None


def test_generic_full_result_survives_local_output_removal_and_owner_http_read(tmp_path, monkeypatch):
    """Generic result artifact contract shared with #454; synthetic transports only."""
    import json
    import urllib.error
    from flask import Flask
    from tests.keycloak_research_fixture import ResearchIdentityFixture
    from tests.manager_keycloak_fixture import install_manager_identity
    from server.jobs.storage.couchdb_reports import CouchDBObjectStore
    from server.modules.research import research_bp

    repo, record, row = fixture(tmp_path, monkeypatch)
    authority = ResearchIdentityFixture(['owner'])
    install_manager_identity(monkeypatch, authority, server_id='isolated',
                             username='owner', token_alias='owner-token')
    monkeypatch.setattr('server.identity.user_session.oidc_settings',
                        lambda: {'issuer': authority.issuer})
    record.owner_issuer = authority.issuer
    record.owner_subject = authority.users['owner']['id']
    path = tmp_path / row['relative_path']
    full = {'schema_version': 1, 'members': [{'id': f'product-{i}', 'value': i / 1000}
                                          for i in range(1000)]}
    raw = json.dumps(full, sort_keys=True).encode()
    path.write_bytes(raw)
    row.update(size_bytes=len(raw), content_hash=hashlib.sha256(raw).hexdigest(),
               name='result', file_name='screening-result.json')
    docs, blobs, writes = {}, {}, []

    def transport(self, method, url, body=None, content_type='application/json', **options):
        logical = url.partition('?')[0]
        if method == 'GET':
            if logical in docs:
                return 200, json.dumps(docs[logical]).encode()
            return 200, blobs[logical]
        assert method == 'PUT'
        writes.append(logical)
        if logical == f'report:{record.job_id}:1':
            if logical in docs:
                raise urllib.error.HTTPError('http://isolated', 409, 'conflict', {}, None)
            docs[logical] = {**json.loads(body), '_rev': '1-isolated', '_attachments': {}}
        else:
            # Production publisher transfers the frozen file handle, not the summary.
            assert not isinstance(body, bytes)
            blobs[logical] = body.read()
            docs[f'report:{record.job_id}:1']['_attachments'][logical.rsplit('/', 1)[1]] = {'length': len(blobs[logical])}
        return 201, b'{}'

    monkeypatch.setattr(CouchDBObjectStore, '_request', transport)
    monkeypatch.setattr('server.identity.keycloak_authorization.ensure_keycloak_resource', authority.ensure_resource)
    def decision(token, *, resource_id, scope, use_cache):
        assert use_cache is False and scope == 'read'
        resource = next(value for value in authority.resources.values() if value['_id'] == resource_id)
        return authority._allows(token, resource, scope)
    monkeypatch.setattr('server.identity.keycloak_authorization.keycloak_authorized', decision)
    with authority.as_user('owner'):
        ref = publish_retained_outputs(repo, record)
        assert publish_retained_outputs(repo, record) == ref
    assert len(writes) == 3  # document retry is checked; completed blob is reused.
    path.unlink()
    assert not path.exists()
    app = Flask(__name__); app.secret_key = 'isolated'; app.register_blueprint(research_bp)
    client = app.test_client()
    assert client.get(f'/api/job-test-reports/{ref}').status_code == 401
    client.set_cookie('ft-manager-session', 'synthetic-token-0')
    for prefix in ('/api/job-test-reports', '/api/reports'):
        response = client.get(f'{prefix}/{ref}')
        assert response.status_code == 200
        doc = response.get_json()['document']
        assert set(doc['attachments']) == {'values.json'}  # path basename, not UI label/name.
        response = client.get(f'{prefix}/{ref}/attachments/values.json')
        assert response.status_code == 200
        assert hashlib.sha256(response.data).hexdigest() == row['content_hash']
        assert response.get_json(force=True) == full
        assert len(response.data) > 4096
