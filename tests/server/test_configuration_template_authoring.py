"""Owner, pagination and revision contracts used by the React template library."""

from copy import deepcopy

import pytest

import settings as Settings
from server.manager.services.test_authoring import (
    TestAuthoringError as AuthoringError,
    TestAuthoringService as AuthoringService,
)


def test_template_library_edits_require_the_selected_workspace_and_template_revisions(monkeypatch, tmp_path):
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "templates.sqlite")
    service = AuthoringService()
    root = "/api/test-authoring"
    catalog = root + "/configuration-templates"
    workspace = service.write("POST", root + "/workspaces", owner="alice", payload={"title": "Rates"}).payload["workspace"]
    base = root + "/workspaces/" + workspace["workspace_id"] + "/configuration"
    snapshot = workspace["configuration"]
    configuration = deepcopy(snapshot["payload"])
    configuration["analyses"]["ic"] = {}
    configuration["shared"]["scenario"] = "first"
    document = {
        "plan_version": 2,
        "run_spec": {"analyses": ["ic"], "configuration": configuration, "output_requests": ["ic_series"]},
        "execution": {
            "mode": "auto", "manager_id": "intranet", "bundles": [{"bundle_id": "A", "owner": "alice"}],
            "resolved": {"target": {"node_id": "former-worker"}, "inputs": []}, "resolved_ref": "old",
        },
    }
    saved = service.write("PUT", base, owner="alice", payload={
        "expected_revision": snapshot["revision"], "execution_plan": document,
    }).payload["configuration"]
    revision = saved["revision"]
    with pytest.raises(AuthoringError) as conflict:
        service.write("POST", base + "/templates", owner="alice", payload={
            "name": "Rates", "expected_source_revision": revision - 1,
        })
    assert conflict.value.status == 409
    assert conflict.value.details["code"] == "workspace_revision_changed"

    for name in ("Rates", "Metals"):
        created = service.write("POST", base + "/templates", owner="alice", payload={
            "name": name, "expected_source_revision": revision,
        }).payload["template"]
        assert created["execution_plan"]["execution"] == {
            "mode": "auto", "manager_id": "intranet", "bundles": [{"bundle_id": "A", "owner": "alice"}],
        }
    query = {"view": ["summary"], "page_size": ["1"], "page": ["2"]}
    page = service.get(catalog, owner="alice", query=query).payload
    assert page["total"] == 2 and page["page"] == 2
    assert len(page["templates"]) == 1
    assert set(page["templates"][0]) == {"configuration_id", "name", "revision", "updated_at", "schema_version"}
    assert service.get(catalog, owner="bob", query=query).payload["templates"] == []
    row = service.get(catalog, owner="alice", query={**query, "q": ["Rates"]}).payload["templates"][0]
    item = catalog + "/" + row["configuration_id"]

    overwrite = {
        "workspace_id": workspace["workspace_id"], "expected_source_revision": revision,
        "expected_template_revision": row["revision"],
    }
    assert service.write("PUT", item, owner="alice", payload=overwrite).payload["template"]["revision"] == 2
    for method, path, payload in [
        ("PUT", item, overwrite),
        ("DELETE", item, {"expected_template_revision": 1}),
        ("POST", base + "/load-template", {
            "configuration_id": row["configuration_id"], "expected_revision": revision, "expected_template_revision": 1,
        }),
    ]:
        with pytest.raises(AuthoringError) as conflict:
            service.write(method, path, owner="alice", payload=payload)
        assert conflict.value.status == 409
        assert conflict.value.details["code"] == "template_revision_changed"

    loaded = service.write("POST", base + "/load-template", owner="alice", payload={
        "configuration_id": row["configuration_id"], "expected_revision": revision, "expected_template_revision": 2,
    }).payload["configuration"]
    assert loaded["revision"] == revision + 1
    assert loaded["execution_plan"]["run_spec"]["output_requests"] == ["ic_series"]
    assert loaded["payload"]["shared"]["scenario"] == "first"
    assert loaded["source_configuration_id"] == row["configuration_id"]
    assert service.write("DELETE", item, owner="alice", payload={"expected_template_revision": 2}).status == 200
    assert service.get(catalog, owner="alice", query=query).payload["total"] == 1
