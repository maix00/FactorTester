"""Registered branch publication over the existing outbox and Research API."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from urllib.parse import quote, urlencode

from .authoring.tree_bundle import bundle_from_snapshot
from .authoring.tree_paths import report_tree_paths
from .authoring.tree_projection import project_snapshot
from .authoring.tree_store import load_head, tree_lock
from .public_research.object_uploads import ResearchObjectUpload, projection_hash
from .public_research.projection import build_upload_projection


def publication_path(research_id, report_id, publication_id=''):
    if any(not isinstance(value, str) or not value or len(value) > 512
           for value in (research_id, report_id)):
        raise ValueError('Research and Report bindings are required')
    path = '/api/research/' + quote(research_id, safe='') + '/reports/' + quote(report_id, safe='') + '/couchdb-publication'
    if publication_id:
        if not re.fullmatch(r'p-[0-9a-f]{64}', publication_id):
            raise ValueError('CouchDB publication reference is invalid')
        path += '/' + publication_id
    return path


def read_registered_branch(client, publication_id, *, research_id, report_id,
                           generation=None, projection_hash='', server_id='', chapter_id=''):
    path = publication_path(research_id, report_id, publication_id)
    query = {'server_id': server_id} if server_id else {}
    if generation is not None or projection_hash:
        if type(generation) is not int or generation < 0 or not re.fullmatch(r'[0-9a-f]{64}', projection_hash):
            raise ValueError('frozen branch generation and projection hash are required')
        query.update(generation=generation, projection_hash=projection_hash)
    metadata = client._expect_success(client.session.get(path, query={**query, 'metadata_only': '1'}))
    record = metadata['publication']
    if (not isinstance(record, dict) or (record.get('publication_id'), record.get('report_id')) != (publication_id, report_id)
            or type(record.get('generation')) is not int or record['generation'] < 0
            or not re.fullmatch(r'[0-9a-f]{64}', str(record.get('projection_hash') or ''))
            or (server_id and server_id != 'local' and record.get('storage_server_id') != server_id)):
        raise ValueError('branch read returned another publication')
    if generation is not None and (record.get('generation'), record.get('projection_hash')) != (generation, projection_hash):
        raise ValueError('branch read returned another frozen revision')
    query.update(generation=record['generation'], projection_hash=record['projection_hash'])
    value = client._expect_success(client.session.get(path, query={**query,
        'view': 'chapter' if chapter_id else 'index', **({'chapter_id': chapter_id} if chapter_id else {})}))
    if (value.get('report_id'), value.get('generation'), value.get('projection_hash')) != (
            report_id, record['generation'], record['projection_hash']):
        raise ValueError('branch content differs from its publication metadata')
    authoring = metadata.get('authoring')
    if authoring is not None and not chapter_id:
        if (not isinstance(authoring, dict) or not re.fullmatch(r'[0-9a-f]{64}', str(authoring.get('sha256') or ''))
                or type(authoring.get('size_bytes')) is not int or not 0 < authoring['size_bytes'] <= 8*1024*1024
                or authoring.get('generation') != record['generation'] or not isinstance(authoring.get('root_ref'), str)):
            raise ValueError('branch authoring descriptor is invalid')
        value['authoring_bundle'] = {'transport': 'couchdb', 'research_id': research_id, 'report_id': report_id,
            'publication_id': publication_id, 'server_id': server_id, 'generation': record['generation'],
            'projection_hash': record['projection_hash'], 'root_ref': authoring['root_ref'],
            'size_bytes': authoring['size_bytes'], 'content_hash': authoring['sha256']}
    return value


def download_authoring(client, publication_id, descriptor):
    if descriptor.get('publication_id') != publication_id or not re.fullmatch(r'[0-9a-f]{64}', descriptor['content_hash']):
        raise ValueError('authoring publication binding differs')
    path = publication_path(descriptor['research_id'], descriptor['report_id'], publication_id)
    query = {key: descriptor[key] for key in ('generation', 'projection_hash')}
    if descriptor.get('server_id'): query['server_id'] = descriptor['server_id']
    return client.session.download(path+'/attachments/report_authoring/'+descriptor['content_hash']+'?'+urlencode(query),
                                   maximum_bytes=descriptor['size_bytes']).content


def publish_registered_branch(publisher, scope, branch):
    owner = (scope.profile.get('session_binding') or {}).get('principal_ref')
    binding = {'research_id': branch['research_id'], 'branch_generation': branch['generation'],
               'branch_revision': branch['revision'], 'expected_revision': None,
               'manager_hash': hashlib.sha256(publisher.manager_url.encode()).hexdigest()}
    # Resume the exact persisted bytes before taking a newer local snapshot.
    for pending in publisher.outbox.pending():
        if (pending['kind'] == 'couchdb_publish' and pending['owner_ref'] == owner
                and pending['report_id'] == branch['report_id'] and pending['profile_ref'] == branch['profile_ref']
                and pending['branch_ref'] == branch['branch_id']
                and pending.get('couchdb_binding', {}).get('research_id') == binding['research_id']
                and pending['couchdb_binding'].get('manager_hash') == binding['manager_hash']):
            return publisher._sync_operation(pending['operation_id'])
    paths = report_tree_paths(scope.package_root, branch['branch_id'])
    with tree_lock(paths):
        head = load_head(paths)
        snapshot = project_snapshot(paths, head)
        projection = build_upload_projection(snapshot)
        raw = bundle_from_snapshot(snapshot, package_root=scope.package_root, branch_id=branch['branch_id'])
    if head['report_id'] != branch['report_id'] or not raw or len(raw) > 8 * 1024 * 1024:
        raise ValueError('registered report authoring identity or byte budget differs')
    binding['authoring_root_ref'] = head['root_ref']
    path = publication_path(branch['research_id'], branch['report_id'], branch.get('publication_id') or '')
    if branch.get('publication_id'):
        current = publisher._request('GET', path + '?' + urlencode({'metadata_only': '1', 'requires_publish': '1',
                                                                   'profile_ref': branch['profile_ref']}))['publication']
        if (current.get('publication_id'), current.get('report_id'), current.get('branch_ref')) != (
                branch['publication_id'], branch['report_id'], branch['branch_id']):
            raise ValueError('registered branch publication identity changed')
        if (current.get('generation'), current.get('projection_hash')) not in {
                (branch['generation'], branch['revision']), (head['generation'], projection['projection_hash'])}:
            raise ValueError('registered branch publication advanced concurrently')
        binding['expected_revision'] = current['revision']
    digest = hashlib.sha256(raw).hexdigest()
    operation_id = publisher.outbox.enqueue_publish(owner_ref=owner, profile_ref=branch['profile_ref'],
        report_id=head['report_id'], publication_key='couchdb:' + branch['research_id'] + ':' + head['report_id'] + ':' + branch['branch_id'],
        branch_ref=branch['branch_id'], visibility='private', authorized_users=(), projection=projection,
        public_title='', show_profile=False, couchdb_binding=binding,
        uploads=(ResearchObjectUpload(object_kind='report_authoring', object_id=digest,
            filename='report-authoring.zip', content_type='application/zip', content_hash=digest, content=raw),))
    return publisher._sync_operation(operation_id)


def sync_branch_operation(publisher, operation_id, operation):
    manifest, projection = operation['manifest'], operation['projection']
    binding = manifest.get('couchdb_binding')
    if (not isinstance(binding, dict) or binding.get('manager_hash') != hashlib.sha256(publisher.manager_url.encode()).hexdigest()
            or projection_hash(projection) != manifest['projection_hash']
            or projection.get('report_id') != manifest['report_id'] or projection.get('generation') != manifest['generation']):
        raise ValueError('queued CouchDB branch binding or projection differs')
    uploads = operation.get('uploads') or ()
    if len(uploads) != 1 or uploads[0].object_kind != 'report_authoring' or uploads[0].size_bytes > 8*1024*1024:
        raise ValueError('queued authoring snapshot is invalid')
    upload = uploads[0]
    payload = {'branch_ref': manifest['branch_ref'], 'profile_ref': manifest['profile_ref'], 'projection': projection,
               'expected_revision': binding['expected_revision'],
               'authoring': {'sha256': upload.content_hash, 'root_ref': binding['authoring_root_ref'],
                             'content_base64': base64.b64encode(upload.content).decode('ascii')}}
    if len(json.dumps(payload, ensure_ascii=False).encode()) > 30*1024*1024:
        raise ValueError('queued publication exceeds the Manager request budget')
    receipt = manifest.get('couchdb_receipt')
    if receipt is None:
        receipt = publisher._request('POST', publication_path(binding['research_id'], manifest['report_id']), payload=payload)['publication']
    if (not isinstance(receipt, dict) or not re.fullmatch(r'p-[0-9a-f]{64}', str(receipt.get('publication_id') or ''))
            or receipt.get('report_id') != manifest['report_id'] or receipt.get('generation') != manifest['generation']
            or receipt.get('projection_hash') != manifest['projection_hash'] or not isinstance(receipt.get('revision'), str)
            or not receipt['revision'] or len(receipt['revision']) > 256):
        raise ValueError('CouchDB publication receipt differs from the frozen branch')
    publisher.outbox.update(operation_id, state='syncing', couchdb_receipt=receipt)
    branches_path = '/api/research/reports/' + quote(manifest['report_id'], safe='') + '/branches'
    rows = publisher._request('GET', branches_path)['branches']
    current = next((row for row in rows if row['branch_id'] == manifest['branch_ref']), None)
    if (current is None or (current['principal_ref'], current['profile_ref'], current['research_id']) != (
            manifest['owner_ref'], manifest['profile_ref'], binding['research_id'])):
        raise ValueError('queued branch writer binding changed')
    if (current['generation'], current['revision'], current['publication_id']) != (
            manifest['generation'], manifest['projection_hash'], receipt['publication_id']):
        current = publisher._request('POST', branches_path+'/'+quote(manifest['branch_ref'], safe='')+'/publish', payload={
            'profile_ref': manifest['profile_ref'], 'publication_id': receipt['publication_id'],
            'expected_generation': binding['branch_generation'], 'expected_revision': binding['branch_revision']})['branch']
    if (current['generation'], current['revision'], current['publication_id']) != (
            manifest['generation'], manifest['projection_hash'], receipt['publication_id']):
        raise ValueError('Manager branch receipt differs from the frozen publication')
    if (current.get('principal_ref'), current.get('profile_ref'), current.get('research_id'),
            current.get('report_id'), current.get('branch_id')) != (
            manifest['owner_ref'], manifest['profile_ref'], binding['research_id'], manifest['report_id'], manifest['branch_ref']):
        raise ValueError('Manager branch receipt differs from its registered writer')
    publisher.outbox.update(operation_id, state='completed', last_error='', publication_id=receipt['publication_id'])
    return {'status': 'synced', 'operation_id': operation_id, 'branch': current, **receipt,
            'storage_server_id': current['storage_server_id'], 'uploaded_objects': 1}
