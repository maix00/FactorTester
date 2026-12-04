from pathlib import Path

import pytest

from server.manager.services.agent_workspace import ensure_server_profile_workspace
from server.manager.services.server_research import ServerResearchService
from server.manager.storage.profile_runtime_store import ProfileRuntimeStore
from tools.cli.release.research_reporting.authoring.tree_fork import fork_report_tree
from tools.cli.release.research_reporting.workspace import initialize_report_workspace

PRINCIPAL = "GTHT@MaxJJW@392452984564"


def _service(tmp_path: Path) -> tuple[ServerResearchService, str]:
    data_root = tmp_path / "data"
    profile_id = "profile-main"
    workspace = ensure_server_profile_workspace(data_root, PRINCIPAL, profile_id)
    runtime_store = ProfileRuntimeStore(tmp_path / "manager.sqlite")
    runtime_store.bind(
        PRINCIPAL,
        profile_id,
        runtime_kind="server",
        executor_id="public-1",
        workspace_relpath="users/profile/profiles/profile-main",
    )
    initialize_report_workspace(
        workspace_root=workspace,
        report_workspace_id="report-one",
        report_id="report-report-one",
        branch_id="main",
        workspace_id="profile-main",
        title="服务器 Agent 报告",
        branch_ref="report-branch:main",
    )
    return ServerResearchService(data_root, runtime_store, server_id="public-1"), profile_id


def test_server_agent_report_is_listed_and_read_from_canonical_workspace(tmp_path):
    service, profile_id = _service(tmp_path)

    rows = service.list_owner(PRINCIPAL)

    assert len(rows) == 1
    row = rows[0]
    assert row["server_ref"] == f"{profile_id}:report-one:main"
    assert row["build_source"] == "server_agent"
    assert row["sharing_state"] == "not_shared"
    assert row["is_shared"] is False

    index = service.index(PRINCIPAL, row["server_ref"])
    assert index["profile_id"] == profile_id
    assert index["report_workspace_id"] == "report-one"
    assert index["branch_id"] == "main"
    assert index["title"] == "服务器 Agent 报告"
    assert index["access"]["build_source"] == "server_agent"
    assert index["access"]["sharing_state"] == "not_shared"


def test_server_report_reader_lists_sibling_branches_in_one_work_package(tmp_path):
    service, profile_id = _service(tmp_path)
    row = service.list_owner(PRINCIPAL)[0]
    package_root = service._location(PRINCIPAL, row["server_ref"])["package_root"]
    fork_report_tree(
        package_root=package_root,
        source_branch_id="main",
        target_branch_id="alternative",
        target_report_id=row["report_id"],
    )

    index = service.index(PRINCIPAL, row["server_ref"])

    assert [item["branch_ref"] for item in index["branches"]] == [
        "alternative", "main",
    ]
    assert sum(bool(item["selected"]) for item in index["branches"]) == 1
    assert index["branches"][1]["publication_id"] == (
        f"server:{profile_id}:report-one:main"
    )


def test_server_agent_report_can_be_explicitly_shared_with_provenance(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from tests.keycloak_research_fixture import ResearchIdentityFixture
    from tests.manager_keycloak_fixture import install_manager_identity
    from tests.server.test_couchdb_research_publication import Couch
    from server.manager.services.research_couchdb_publication import ResearchCouchPublicationService
    from tools.cli.release.research_reporting.authoring.tree_projection import load_snapshot
    from tools.cli.release.research_reporting.public_research.projection import build_upload_projection

    authority = ResearchIdentityFixture([PRINCIPAL, "reader"])
    sessions = install_manager_identity(monkeypatch, authority, server_id="public-1", username=PRINCIPAL)
    service, profile_id = _service(tmp_path)
    row = service.list_owner(PRINCIPAL)[0]
    catalog = authority.catalog(tmp_path / "research.sqlite")
    with authority.as_user(PRINCIPAL):
        research = catalog.create_research(owner_ref=PRINCIPAL, title="Server report", profile_ref=profile_id)
        registered = catalog.register_report(research["research_id"], actor=PRINCIPAL,
            report_id=row["report_id"], build_source="server_agent",
            source_ref=row["server_ref"], profile_ref=profile_id)
    store = Couch()
    publication = ResearchCouchPublicationService(
        state=SimpleNamespace(server_id="public-1", public_server=False, managed_organizations=("fixture-org",)),
        catalog=catalog, store=store, authorize_many=authority.decisions)
    owner_session = next(value for token, value in sessions.items()
                         if token.startswith("synthetic-token-") and value["username"] == PRINCIPAL)
    reader_session = next(value for token, value in sessions.items()
                          if token.startswith("synthetic-token-") and value["username"] == "reader")
    location = service._location(PRINCIPAL, row["server_ref"])
    projection = build_upload_projection(load_snapshot(package_root=location["package_root"], branch_id="main"))
    assert projection["report_id"] == service.projection(PRINCIPAL, row["server_ref"])["report_id"]
    with authority.as_user(PRINCIPAL):
        result = publication.publish(session=owner_session, research_id=research["research_id"],
            report_id=row["report_id"], branch_ref="main",
            projection=projection, expected_revision=None)
    assert registered["build_source"] == "server_agent"
    assert registered["source_ref"] == row["server_ref"]
    head = next(doc for doc in store.docs.values() if doc.get("kind") == "research_report")
    assert head["publication"]["owner_ref"] == PRINCIPAL
    assert head["publication"]["storage_server_id"] == "public-1"
    assert head["owner_identity_id"] == authority.resolve_user(PRINCIPAL)["identity_id"]
    assert head["report_id"] == row["report_id"]
    def read():
        with authority.as_user("reader"):
            return publication.read(session=reader_session, research_id=research["research_id"],
                                    report_id=row["report_id"], publication_ref=result["publication_id"])
    with pytest.raises(PermissionError):
        read()
    authority.grant(actor=PRINCIPAL, kind="research_report", ref=row["report_id"], target="reader", scopes=["read"])
    assert read()["projection"]["report_id"] == row["report_id"]
    authority.grant(actor=PRINCIPAL, kind="research_report", ref=row["report_id"], target="reader", scopes=[])
    with pytest.raises(PermissionError):
        read()


def test_server_research_reference_is_owner_and_shape_scoped(tmp_path):
    service, _profile_id = _service(tmp_path)

    with pytest.raises(PermissionError):
        service.projection("other-owner", "profile-main:report-one:main")
    with pytest.raises(ValueError, match="reference is invalid"):
        service.projection(PRINCIPAL, "profile-main:report-one:main:extra")
