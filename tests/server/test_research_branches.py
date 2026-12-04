import pytest
from scripts.test.historical_research_catalog import HistoricalResearchCatalog as ResearchCatalog


def setup(tmp_path):
    catalog = ResearchCatalog(tmp_path / 'research.sqlite')
    rid = catalog.create_research(owner_ref='alice', title='shared')['research_id']
    catalog.register_report(rid, actor='alice', report_id='report', title='report', profile_ref='self')
    catalog.add_membership(rid, actor='alice', principal_ref='bob', profile_ref='self', role='editor')
    catalog.create_workspace(rid, actor='alice', principal_ref='bob', profile_ref='self', title='bob')
    return catalog, rid


def publish(catalog, branch, actor='alice', generation=1, expected=0):
    return catalog.publish_report_branch('report', branch, actor=actor, profile_ref='self',
                                         expected_generation=expected, expected_revision='' if not expected else 'a' * 64,
                                         generation=generation, revision='a' * 64,
                                         publication_id='p' * 24, storage_server_id='server-one')


def test_report_branch_identity_is_not_profile_name_and_fork_is_versioned(tmp_path):
    catalog, _ = setup(tmp_path)
    first = catalog.reserve_report_branch('report', actor='alice', profile_ref='self', branch_id='main')
    assert first['status'] == 'reserved'
    assert catalog.list_report_branches('report', viewer='bob') == []
    with pytest.raises(ValueError, match='another writer'):
        catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='main')
    published = publish(catalog, 'main')
    assert published['status'] == 'active'
    bob = catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='bob-review',
                                        source_branch_id='main', source_generation=1, source_revision='a' * 64)
    assert bob['report_id'] == published['report_id']
    assert bob['principal_ref'] == 'bob' and bob['workspace_id'] != first['workspace_id']
    assert catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='bob-review',
                                        source_branch_id='main', source_generation=1, source_revision='a' * 64) == bob
    with pytest.raises(ValueError, match='version'):
        catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='stale',
                                      source_branch_id='main', source_generation=0, source_revision='a' * 64)


def test_branch_writer_and_revocation_are_checked_at_each_write(tmp_path):
    catalog, rid = setup(tmp_path)
    catalog.reserve_report_branch('report', actor='alice', profile_ref='self', branch_id='main')
    with pytest.raises(PermissionError, match='writer Profile'):
        publish(catalog, 'main', actor='bob')
    publish(catalog, 'main')
    with pytest.raises(ValueError, match='conflict'):
        publish(catalog, 'main', generation=2, expected=0)
    assert publish(catalog, 'main')['generation'] == 1  # idempotent retry
    catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='review')
    catalog.remove_membership(rid, actor='alice', profile_ref='self', principal_ref='bob')
    with pytest.raises(PermissionError, match='exact Profile'):
        publish(catalog, 'review', actor='bob')
    with pytest.raises(PermissionError):
        catalog.list_report_branches('report', viewer='bob')


def test_editor_publication_read_is_bound_to_registered_identity_and_live_grants(tmp_path):
    catalog, rid = setup(tmp_path)
    catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='review')
    publish(catalog, 'review', actor='bob')
    record = {'report_id': 'report', 'owner_ref': 'bob', 'publication_id': 'p' * 24}
    assert catalog.can_read_publication(record, 'alice')
    assert not catalog.can_read_publication({**record, 'publication_id': 'q' * 24}, 'alice')
    assert not catalog.can_read_publication({**record, 'owner_ref': 'mallory'}, 'alice')
    assert not catalog.can_read_publication(record, 'stranger')
    reports = catalog.list_reports(rid, viewer='alice')
    assert any(b['branch_ref'] == 'review' and b['principal_ref'] == 'bob' for b in reports[0]['branches'])
    catalog.remove_membership(rid, actor='alice', profile_ref='self', principal_ref='bob')
    assert catalog.can_read_publication(record, 'alice')  # historical work remains available to the report owner
    assert not catalog.can_read_publication(record, 'bob')


def test_branch_http_verifies_real_publication_identity_and_version(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from server.manager.http import research_branch_routes as routes
    from server.manager.http.research_catalog_routes import ResearchCatalogRoutesMixin
    catalog, _ = setup(tmp_path)
    catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='review')
    publication = {'report_id': 'report', 'owner_ref': 'bob', 'profile_ref': 'self',
                   'branch_ref': 'review', 'publication_id': 'p' * 24, 'generation': 1,
                   'projection_hash': 'a' * 64, 'storage_server_id': 'actual-source'}
    index = {'report_id': 'report', 'generation': 1, 'projection_hash': 'a' * 64}
    class Handler(ResearchCatalogRoutesMixin):
        state = SimpleNamespace(research_catalog=catalog)
        def _research_service(self):
            return SimpleNamespace(list_visible=lambda actor: [publication], index=lambda pid, actor: index)
    responses = []
    monkeypatch.setattr(routes, 'json_response', lambda h, body, status=200: responses.append((body, status)))
    request = SimpleNamespace(path='/api/research/reports/report/branches/review/publish')
    payload = {'profile_ref': 'self', 'publication_id': 'p' * 24, 'expected_generation': 0,
               'expected_revision': '', 'generation': 999, 'revision': 'forged', 'storage_server_id': 'forged'}
    publication['owner_ref'] = 'mallory'
    with pytest.raises(PermissionError):
        Handler()._post_report_branch_route(request, 'bob', payload)
    publication['owner_ref'] = 'bob'
    index['generation'] = 2
    with pytest.raises(ValueError, match='changed during verification'):
        Handler()._post_report_branch_route(request, 'bob', payload)
    index['generation'] = 1
    assert Handler()._post_report_branch_route(request, 'bob', payload)
    branch = responses[-1][0]['branch']
    assert branch['generation'] == 1 and branch['storage_server_id'] == 'actual-source'


def test_branch_http_agent_cannot_choose_another_profile():
    from types import SimpleNamespace
    from server.manager.http.research_branch_routes import ResearchBranchRoutesMixin
    handler = ResearchBranchRoutesMixin()
    handler.state = SimpleNamespace(session_authentication=lambda token: 'agent',
                                    agent_session_matches=lambda token, profile, claim: profile == 'bound')
    handler._bearer_token = lambda: 'test-token'
    handler.headers = {'X-FactorTester-Agent-Claim': 'claim'}
    handler._require_branch_profile_actor('bound')
    with pytest.raises(PermissionError, match='another Profile'):
        handler._require_branch_profile_actor('other')


def test_public_research_does_not_mask_editor_profile_role(tmp_path):
    catalog, rid = setup(tmp_path)
    catalog.update_research(rid, actor='alice', visibility='public')
    catalog.add_membership(rid, actor='alice', principal_ref='bob', profile_ref='reader-profile', role='viewer')
    catalog.create_workspace(rid, actor='bob', principal_ref='bob', profile_ref='self', title='Bob')
    catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='empty')
    empty = catalog.publish_report_branch('report', 'empty', actor='bob', profile_ref='self',
        expected_generation=0, expected_revision='', generation=0, revision='a' * 64,
        publication_id='p' * 24, storage_server_id='server-one')
    assert empty['status'] == 'active'
    with pytest.raises(PermissionError):
        catalog.reserve_report_branch('report', actor='bob', profile_ref='reader-profile', branch_id='reader-write')


def test_registered_head_replaces_legacy_source_without_merging_other_profiles(tmp_path):
    catalog, rid = setup(tmp_path)
    from tools.data.sqlite.db import connect_sqlite
    with connect_sqlite(catalog.db_path) as conn:
        conn.execute("UPDATE research_catalog_reports SET source_ref='self:package:main', build_source='server_agent' WHERE report_id='report'")
    catalog.reserve_report_branch('report', actor='alice', profile_ref='self', branch_id='main')
    publish(catalog, 'main')
    report = catalog.list_reports(rid, viewer='alice')[0]
    assert len(report['branches']) == 1
    assert report['branches'][0]['publication_id'] == 'p' * 24


def test_http_branch_projection_preserves_registered_head_and_profile_identity():
    from types import SimpleNamespace
    from server.manager.http.research_catalog_routes import ResearchCatalogRoutesMixin
    class Handler(ResearchCatalogRoutesMixin):
        def _research_service(self):
            return SimpleNamespace(list_visible=lambda viewer: [
                {'report_id': 'report', 'owner_ref': 'alice', 'profile_ref': 'self',
                 'branch_ref': 'main', 'publication_id': 'old-snapshot'},
                {'report_id': 'report', 'owner_ref': 'alice', 'profile_ref': 'self',
                 'branch_ref': '', 'publication_id': 'initial-default-snapshot'},
                {'report_id': 'report', 'owner_ref': 'alice', 'profile_ref': 'other',
                 'branch_ref': 'main', 'publication_id': 'other-profile'},
            ])
    current = {'branch_id': 'main', 'branch_ref': 'main', 'status': 'active',
               'principal_ref': 'alice', 'profile_ref': 'self', 'publication_id': 'current'}
    report = {'report_id': 'report', 'owner_ref': 'alice', 'profile_ref': 'self', 'branches': [current]}
    branches = Handler()._research_catalog_publication_branches([report], 'alice')[0]['branches']
    assert [branch['publication_id'] for branch in branches] == ['current', 'other-profile']

@pytest.mark.parametrize('role', ['contributor', 'editor', 'owner'])
def test_collaborator_can_fork_own_branch_but_cannot_administer_research(tmp_path, role):
    catalog, rid = setup(tmp_path)
    catalog.add_membership(rid, actor='alice', principal_ref='bob', profile_ref='work', role=role)
    catalog.create_workspace(rid, actor='bob', principal_ref='bob', profile_ref='work')
    catalog.reserve_report_branch('report', actor='alice', profile_ref='self', branch_id='main')
    publish(catalog, 'main')
    branch = catalog.reserve_report_branch('report', actor='bob', profile_ref='work', branch_id='mine',
        source_branch_id='main', source_generation=1, source_revision='a' * 64)
    assert branch['principal_ref'] == 'bob'
    catalog.publish_report_branch('report', 'mine', actor='bob', profile_ref='work',
        expected_generation=0, expected_revision='', generation=1, revision='b' * 64,
        publication_id='z' * 24, storage_server_id='server-two')
    assert catalog.can_read_authoring_publication(
        {'report_id': 'report', 'owner_ref': 'alice', 'publication_id': 'p' * 24}, 'bob')
    with pytest.raises(PermissionError):
        catalog.add_membership(rid, actor='bob', principal_ref='mallory', profile_ref='self', role='owner')
    with pytest.raises(PermissionError):
        catalog.create_workspace(rid, actor='bob', principal_ref='alice', profile_ref='self')
    with pytest.raises(PermissionError):
        catalog.update_report(rid, 'report', actor='bob', visibility='public')
    with pytest.raises(PermissionError):
        publish(catalog, 'main', actor='bob')
    catalog.remove_membership(rid, actor='alice', principal_ref='bob', profile_ref='work')
    with pytest.raises(PermissionError):
        catalog.reserve_report_branch('report', actor='bob', profile_ref='work', branch_id='revoked')


def test_viewer_cannot_create_workspace_or_reserve_branch(tmp_path):
    catalog, rid = setup(tmp_path)
    catalog.add_membership(rid, actor='alice', principal_ref='bob', profile_ref='self', role='viewer')
    with pytest.raises(PermissionError):
        catalog.create_workspace(rid, actor='bob', principal_ref='bob', profile_ref='self')
    with pytest.raises(PermissionError):
        catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='denied')
    assert not catalog.can_read_authoring_publication(
        {'report_id': 'report', 'owner_ref': 'alice', 'publication_id': 'p' * 24}, 'bob')


def test_couchdb_branch_reference_uses_verified_store_and_reserved_profile(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from server.manager.http import research_branch_routes as routes
    from server.manager.http.research_catalog_routes import ResearchCatalogRoutesMixin
    catalog, rid = setup(tmp_path)
    catalog.reserve_report_branch('report', actor='bob', profile_ref='self', branch_id='review')
    ref = 'p-' + 'b' * 64
    publication = {'publication_id': ref, 'report_id': 'report', 'branch_ref': 'review',
                   'owner_ref': 'alice', 'generation': 2, 'projection_hash': 'a' * 64,
                   'storage_server_id': 'actual-manager'}
    seen = []
    def read(**kwargs):
        seen.append(kwargs)
        return {'publication': dict(publication), 'publish_authorized': True}
    class Handler(ResearchCatalogRoutesMixin):
        state = SimpleNamespace(research_catalog=catalog, server_id='actual-manager')
        def _session(self): return {'username': 'bob'}
        def _research_service(self): raise AssertionError('CouchDB must not read legacy files')
        def _research_couch_service(self): return SimpleNamespace(read=read)
    responses = []
    monkeypatch.setattr(routes, 'json_response', lambda h, body, status=200: responses.append((body, status)))
    request = SimpleNamespace(path='/api/research/reports/report/branches/review/publish')
    payload = {'profile_ref': 'self', 'publication_id': ref, 'expected_generation': 0,
               'expected_revision': '', 'generation': 999, 'revision': 'forged', 'storage_server_id': 'forged'}
    publication['branch_ref'] = 'wrong'
    with pytest.raises(PermissionError, match='identity does not match'):
        Handler()._post_report_branch_route(request, 'bob', payload)
    publication['branch_ref'] = 'review'
    assert Handler()._post_report_branch_route(request, 'bob', payload)
    result = responses[-1][0]['branch']
    assert result['generation'] == 2 and result['storage_server_id'] == 'actual-manager'
    assert seen[-1] == dict(session={'username': 'bob'}, research_id=rid, report_id='report',
        publication_ref=ref, branch_ref='review', metadata_only=True, requires_publish=True, profile_ref='self')
    choices = catalog._registered_branch_choices('report')
    assert choices[0]['source_kind'] == 'couchdb'
    assert choices[0]['publication_id'] == ref
    with pytest.raises(PermissionError, match='reserved report branch Profile'):
        Handler()._post_report_branch_route(request, 'bob', {**payload, 'profile_ref': 'other'})


@pytest.mark.parametrize('reference', ['p-' + 'x' * 64, 'p-' + 'b' * 63, 'p-' + 'b' * 65, ''])
def test_invalid_publication_namespace_cannot_advance_reserved_branch(tmp_path, reference):
    catalog, _ = setup(tmp_path)
    catalog.reserve_report_branch('report', actor='alice', profile_ref='self', branch_id='main')
    with pytest.raises(ValueError):
        catalog.publish_report_branch('report', 'main', actor='alice', profile_ref='self',
            expected_generation=0, expected_revision='', generation=1, revision='a' * 64,
            publication_id=reference, storage_server_id='server-one')
    assert catalog.list_report_branches('report', viewer='alice')[0]['status'] == 'reserved'


def test_scoped_report_directory_reads_current_heads_in_one_batch(tmp_path, monkeypatch):
    from server.manager.services import research_branches as module
    from server.manager.http.research_catalog_routes import ResearchCatalogRoutesMixin
    from types import SimpleNamespace
    catalog, rid = setup(tmp_path)
    catalog.register_report(rid, actor='alice', report_id='other-report', title='Other', profile_ref='self')
    catalog.reserve_report_branch('report', actor='alice', profile_ref='self', branch_id='main')
    ref = 'p-' + 'c' * 64
    catalog.publish_report_branch('report', 'main', actor='alice', profile_ref='self',
        expected_generation=0, expected_revision='', generation=2, revision='a' * 64,
        publication_id=ref, storage_server_id='institution')
    catalog.reserve_report_branch('other-report', actor='alice', profile_ref='self', branch_id='draft')
    queries = []
    connect = module.connect_sqlite
    def traced(*args, **kwargs):
        connection = connect(*args, **kwargs)
        connection.set_trace_callback(lambda sql: queries.append(sql) if 'FROM research_catalog_branches' in sql else None)
        return connection
    monkeypatch.setattr(module, 'connect_sqlite', traced)
    monkeypatch.setattr(catalog, '_report_branches', lambda *_a: (_ for _ in ()).throw(AssertionError('no per-report source discovery')))
    directory = catalog.list_reports_for_scope(viewer='alice', scope='mine')
    assert len(queries) == 1
    assert {row['report_id'] for row in directory} == {'report', 'other-report'}
    current = next(row for row in directory if row['report_id'] == 'report')
    assert [branch['publication_id'] for branch in current['branches']] == [ref]
    assert current['branches'][0]['source_kind'] == 'couchdb'
    assert next(row for row in directory if row['report_id'] == 'other-report')['branches'] == []
    class Handler(ResearchCatalogRoutesMixin):
        def _research_service(self):
            return SimpleNamespace(list_visible=lambda _viewer: [dict(report_id='report', owner_ref='alice',
                profile_ref='self', branch_ref='main', publication_id='old-mirror')])
    projected = Handler()._research_catalog_publication_branches(directory, 'alice')
    report = next(row for row in projected if row['report_id'] == 'report')
    assert [branch['publication_id'] for branch in report['branches']] == [ref]
    assert report['branches'][0]['source_kind'] == 'couchdb'
