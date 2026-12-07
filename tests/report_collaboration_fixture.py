"""Two private Profiles over normal loopback Manager HTTP and synthetic Keycloak/Couch transports."""
from contextlib import contextmanager
import threading
from types import SimpleNamespace
from server.manager import runtime as manager
from tools.cli.client import FactorTesterClient
from tools.cli.http import HttpSession
from tools.cli.release.local_profile import LocalProfileStore, new_local_profile


@contextmanager
def collaboration_environment(tmp_path, monkeypatch, *, report_id):
    from tests.keycloak_research_fixture import ResearchIdentityFixture
    from tests.manager_keycloak_fixture import install_manager_identity
    from tests.server.test_couchdb_research_publication import Couch
    from server.manager.services import research_couchdb_publication as publication_module
    state = manager.ManagerState(tmp_path / 'repo', 'python', server_id='collaboration-http',
        state_root=tmp_path / 'manager-state', data_root=tmp_path / 'data', managed_organizations=('fixture-org',))
    authority = ResearchIdentityFixture(['alice', 'bob'])
    install_manager_identity(monkeypatch, authority, server_id=state.server_id)
    catalog = authority.catalog(tmp_path/'research.sqlite')
    state.research_catalog = catalog
    state.public_research.read_authorizer = catalog.can_read_publication
    state.public_research.authoring_authorizer = catalog.can_read_authoring_publication
    couch = Couch()
    service_class = publication_module.ResearchCouchPublicationService
    monkeypatch.setattr(publication_module, 'report_store_from_environment', lambda: couch)
    monkeypatch.setattr(publication_module, 'ResearchCouchPublicationService',
        lambda **kwargs: service_class(**kwargs, authorize_many=authority.decisions))
    with authority.as_user('alice'):
        rid = catalog.create_research(owner_ref='alice', title='Shared', profile_ref='self')['research_id']
        ws = catalog.create_workspace(rid, actor='alice', principal_ref='alice', profile_ref='self', title='Owner')
        report = catalog.register_report(rid, actor='alice', report_id=report_id, title='Shared',
                                         profile_ref='self', workspace_id=ws['workspace_id'])
        catalog.add_membership(rid, actor='alice', principal_ref='bob', profile_ref='self', role='editor')
    authority.grant(actor='alice', kind='research_report', ref=report_id, target='bob',
                    scopes=['read','use','write'])
    handler = type('CollaborationHandler', (manager.Handler,), {'state': state})
    control = manager.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    origin = f'http://127.0.0.1:{control.server_address[1]}'
    stores, clients = {}, {}
    for index, user in enumerate(('alice', 'bob')):
        token = f'synthetic-token-{index}'
        clients[user] = FactorTesterClient(HttpSession(origin, bearer_token=token, persist_cookies=False))
        store = LocalProfileStore(tmp_path / user)
        profile = new_local_profile(profile_id='self', display_name=user, server_url=origin,
                                    workspace_root=tmp_path / user / 'workspace')
        profile['session_binding'] = {'principal_ref': user, 'session_ref': 'session-binding:test'}
        store.save(profile)
        stores[user] = store
    thread = threading.Thread(target=control.serve_forever, daemon=True)
    thread.start()
    try:
        yield SimpleNamespace(state=state, catalog=catalog, authority=authority, couch=couch,
            stores=stores, clients=clients, report=report, research_id=rid)
    finally:
        control.shutdown(); control.server_close(); thread.join(timeout=2)
