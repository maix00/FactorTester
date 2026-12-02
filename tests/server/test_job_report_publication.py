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
