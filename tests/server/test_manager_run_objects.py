from __future__ import annotations

import settings as Settings
from server.services import research_runs
from tests.server.research_http_support import manager_research_request


def test_run_spec_endpoint_returns_an_owned_immutable_run_spec(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "run-spec.sqlite")
    run_spec = {
        "run_spec_version": research_runs.RUN_SPEC_VERSION,
        "configuration": {"shared": {}},
        "analyses": ["ic"],
    }
    run = research_runs.create_run(
        owner="owner-1",
        workspace_id="workspace-1",
        configuration_id="configuration-1",
        configuration_revision=3,
        run_spec=run_spec,
    )
    with manager_research_request(tmp_path, owner="owner-1") as request:
        response = request("GET", "/api/run-specs/" + run["run_spec_hash"])

    assert response.status_code == 200
    value = response.json()["run_spec"]
    assert value["run_spec_hash"] == run["run_spec_hash"]
    assert value["run_spec"] == run_spec
    assert value["configuration_revision"] == 3
    assert value["alias_zh"] == "截面 IC"
    assert value["summary_zh"].startswith("截面 IC；")


def test_run_spec_endpoint_does_not_expose_another_users_run_spec(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "private-spec.sqlite")
    run = research_runs.create_run(
        owner="owner-2",
        workspace_id="workspace-2",
        configuration_id="configuration-2",
        configuration_revision=1,
        run_spec={
            "run_spec_version": research_runs.RUN_SPEC_VERSION,
            "configuration": {"shared": {}},
            "analyses": ["ic"],
        },
    )
    with manager_research_request(tmp_path, owner="owner-1") as request:
        response = request("GET", "/api/run-specs/" + run["run_spec_hash"])

        cloned = request("POST", f"/api/runs/{run['run_id']}/clone-workspace",
                         json={"title": "Private run"})
        repeated = request("GET", "/api/run-specs/" + run["run_spec_hash"])

    assert response.status_code == 404
    assert cloned.status_code == 404
    assert repeated.status_code == 404


def test_malformed_run_spec_hash_returns_bad_request(tmp_path) -> None:
    with manager_research_request(tmp_path, owner="owner-1") as request:
        response = request("GET", "/api/run-specs/bad-hash")

    assert response.status_code == 400
    assert "64 lowercase hexadecimal" in response.json()["error"]
