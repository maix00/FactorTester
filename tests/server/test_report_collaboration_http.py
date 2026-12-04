"""Normal registered collaboration over private Manager/CouchDB publication HTTP."""
import pytest
from tests.report_collaboration_fixture import collaboration_environment
from tools.cli.release.research_reporting.collaboration import publish_local_branch, fork_remote_branch
from tools.cli.release.research_reporting.report_space import initialize_report_space
from tools.cli.release.research_reporting.authoring.tree_model import add_component, load_snapshot


def test_client_profile_fork_upload_over_real_control_and_object_http(tmp_path, monkeypatch):
    with collaboration_environment(tmp_path, monkeypatch, report_id='http-report') as env:
        clients, stores, report = env.clients, env.stores, env.report
        catalog, authority, couch, rid = env.catalog, env.authority, env.couch, env.research_id
        initialized = initialize_report_space(stores['alice'], 'self', report)
        package_id = initialized['report_workspace_id']
        package = tmp_path / 'alice/workspace/research' / package_id
        add_component(package_root=package, branch_id='main', component_id='chapter', kind='chapter',
                      title='Real HTTP', parent_id=None, body='', content=None, display_kind='')
        published = publish_local_branch(clients['alice'], stores['alice'], profile_id='self',
                                         report_workspace_id=package_id, branch_id='main')
        assert published['status'] == 'synced', published
        original_read = clients['bob'].read_publication_branch
        def advance_source_then_read(*args, **kwargs):
            add_component(package_root=package, branch_id='main', component_id='later', kind='entry',
                title='', parent_id='chapter', body='Owner advances after the fork is reserved', content=None, display_kind='')
            advanced = publish_local_branch(clients['alice'], stores['alice'], profile_id='self',
                report_workspace_id=package_id, branch_id='main')
            assert advanced['status'] == 'synced' and advanced['generation'] > published['generation']
            monkeypatch.setattr(clients['bob'], 'read_publication_branch', original_read)
            return original_read(*args, **kwargs)
        monkeypatch.setattr(clients['bob'], 'read_publication_branch', advance_source_then_read)
        copied = fork_remote_branch(clients['bob'], stores['bob'], profile_id='self', report_id='http-report',
                                     source_branch_id='main', branch_id='bob-review')
        assert copied['status'] == 'synced', copied
        branches = clients['alice'].report_branch_status('http-report')['branches']
        assert {b['branch_id'] for b in branches} == {'main', 'bob-review'}
        assert {b['principal_ref'] for b in branches} == {'alice', 'bob'}
        target = tmp_path / 'bob/workspace/research' / copied['report_workspace_id']
        snapshot = load_snapshot(package_root=target, branch_id='bob-review')
        assert snapshot['components'][0]['title'] == 'Real HTTP'
        assert len(snapshot['components']) == 1  # The reserved source, not the newer HEAD.
        from tools.cli.http import HttpClientError
        from tools.cli.release.research_reporting.couchdb_branch_publication import publication_path
        from tools.cli.release.research_reporting.public_research.projection import build_upload_projection
        before_admin = couch.head_writes
        with pytest.raises(HttpClientError) as administration:
            clients['bob'].session.post(publication_path(rid, 'http-report'), {
                'branch_ref': 'bob-review', 'projection': build_upload_projection(snapshot),
                'expected_revision': copied['revision']})
        assert administration.value.status == 403 and couch.head_writes == before_admin
        add_component(package_root=target, branch_id='bob-review', component_id='review', kind='entry',
            title='', parent_id='chapter', body='Independent review', content=None, display_kind='')
        request = clients['bob'].session.request
        lost = False
        def lose_publish_response(method, path, **kwargs):
            nonlocal lost
            result = request(method, path, **kwargs)
            if method == 'POST' and path.endswith('/couchdb-publication') and not lost:
                lost = True
                raise OSError('synthetic lost successful response')
            return result
        monkeypatch.setattr(clients['bob'].session, 'request', lose_publish_response)
        pending = publish_local_branch(clients['bob'], stores['bob'], profile_id='self',
            report_workspace_id=copied['report_workspace_id'], branch_id='bob-review')
        assert pending['status'] == 'pending_sync'
        frozen_generation = load_snapshot(package_root=target, branch_id='bob-review')['head']['generation']
        add_component(package_root=target, branch_id='bob-review', component_id='later-review', kind='entry',
            title='', parent_id='chapter', body='A newer local draft', content=None, display_kind='')
        resumed = publish_local_branch(clients['bob'], stores['bob'], profile_id='self',
            report_workspace_id=copied['report_workspace_id'], branch_id='bob-review')
        assert resumed['status'] == 'synced' and resumed['generation'] == frozen_generation
        latest = publish_local_branch(clients['bob'], stores['bob'], profile_id='self',
            report_workspace_id=copied['report_workspace_id'], branch_id='bob-review')
        assert latest['status'] == 'synced' and latest['generation'] > frozen_generation
        before = couch.head_writes
        with authority.as_user('alice'):
            catalog.remove_membership(rid, actor='alice', principal_ref='bob', profile_ref='self')
        from tools.cli.release.research_reporting.public_research.client import ManagerRequestError
        with pytest.raises(ManagerRequestError) as revoked:
            publish_local_branch(clients['bob'], stores['bob'], profile_id='self',
                report_workspace_id=copied['report_workspace_id'], branch_id='bob-review')
        assert revoked.value.status_code == 403 and couch.head_writes == before
