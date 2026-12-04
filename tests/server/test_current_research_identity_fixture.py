"""Current creator/resource/reader workflow through production Research adapters."""
from tests.keycloak_research_fixture import ResearchIdentityFixture


def test_private_research_grant_read_download_and_revocation_use_current_scopes(tmp_path):
    authority = ResearchIdentityFixture(["creator", "reader"])
    catalog = authority.catalog(tmp_path / "research.sqlite")
    with authority.as_user("creator"):
        research = catalog.create_research(owner_ref="creator", title="Synthetic research")
        catalog.register_report(research["research_id"], actor="creator", report_id="report-one")
    with authority.as_user("reader"):
        assert catalog.list_reports_for_scope(viewer="reader") == []
    authority.grant(actor="creator", kind="research", ref=research["research_id"], target="reader", scopes=["read", "use"])
    with authority.as_user("reader"):
        report = catalog.list_reports_for_scope(viewer="reader")[0]
        assert report["report_id"] == "report-one"
        assert report["access"]["can_download"] and not report["access"]["can_manage"]
    authority.grant(actor="creator", kind="research", ref=research["research_id"], target="reader", scopes=["read"])
    with authority.as_user("reader"):
        assert not catalog.list_reports_for_scope(viewer="reader")[0]["access"]["can_download"]
    authority.grant(actor="creator", kind="research", ref=research["research_id"], target="reader", scopes=[])
    with authority.as_user("reader"):
        assert catalog.list_reports_for_scope(viewer="reader") == []
    with authority.as_user("creator"):
        assert catalog.list_reports_for_scope(viewer="creator")[0]["access"]["can_manage"]
