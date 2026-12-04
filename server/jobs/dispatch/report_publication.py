"""Publish a successful Job's explicitly retained outputs to central storage."""
from __future__ import annotations
import os
from pathlib import Path


def publish_retained_outputs(repository,record):
    from server.jobs.storage.couchdb_authority import authority_enabled
    if not authority_enabled(): return None
    from server.jobs.artifacts import artifact_root
    from server.jobs.storage.couchdb_reports import CouchDBObjectStore,write_report
    root=artifact_root();files={};hashes={}
    for item in repository.list_artifacts(job_id=record.job_id,owner=record.owner):
        if item.get('artifact_role','output')!='output' or item.get('state')!='active': continue
        relative=Path(item['relative_path']);path=root/relative
        if (relative.is_absolute() or '..' in relative.parts or path.is_symlink()
                or root not in path.resolve().parents or not path.is_file()):
            raise ValueError('retained output is not a regular artifact within its root')
        if path.stat().st_size!=int(item['size_bytes']): raise ValueError('retained output size changed before publication')
        if path.name in files: raise ValueError('central output logical names collide')
        files[path.name]=(path,str(item.get('content_type') or 'application/octet-stream'))
        hashes[path.name]=str(item['content_hash'])
    if not files: return None
    if not record.owner_subject or not record.owner_issuer: raise PermissionError('central publication requires the verified Job owner')
    from server.identity.user_session import oidc_settings
    if record.owner_issuer.rstrip('/') != oidc_settings()['issuer'].rstrip('/'):
        raise PermissionError('central report requires an explicit owner binding in its Keycloak realm')
    url=os.environ.get('FACTORTESTER_COUCHDB_URL','').strip()
    if not url: raise ValueError('central report authority has no configured CouchDB endpoint')
    store=CouchDBObjectStore(url,os.environ.get('FACTORTESTER_COUCHDB_DB','ft_objects'),
        username=os.environ.get('FACTORTESTER_COUCHDB_USER',''),password=os.environ.get('FACTORTESTER_COUCHDB_PASSWORD',''))
    report=write_report(store,job_id=record.job_id,owner=record.owner,revision=record.attempt,
        owner_subject=record.owner_subject,files=files,expected_content_hashes=hashes,
        metadata={'kind':'job_test_report','analysis_kind':record.kind,'run_id':record.run_id,
                  'run_spec_hash':record.run_spec_hash,'job_spec_hash':record.job_spec_hash,
                  'owner_issuer':record.owner_issuer,
                  'source_revision':record.source_revision})
    return report.report_ref
