from __future__ import annotations

from types import SimpleNamespace

import requests

import settings as Settings
from server.services import research_runs
from tests.server.research_http_support import manager_research_request
from tests.scripts.test_worktree_manager_client_app import authenticated_state, running_manager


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



def test_manager_run_spec_targets_the_selected_peer_without_local_fallback(tmp_path, monkeypatch):
    digest = "a" * 64
    state = authenticated_state(tmp_path)
    state.federation_registry = SimpleNamespace(servers=lambda **kwargs: [{
        "server_id": "remote",
        "transfer_node": {"peer_control_endpoint": "http://10.0.0.2:17998"},
    }])
    sent = []
    remote = {
        "source_server_id": "remote",
        "run_spec": {"run_spec_hash": digest, "alias_zh": "远端运行配置"},
    }

    def public_data(route, **kwargs):
        assert route.server_id == "remote" and route.port == 0
        assert route.peer_control_endpoint == "http://10.0.0.2:17998"
        sent.append(kwargs)
        return dict(remote)

    monkeypatch.setattr(state.federation_gateway, "public_data", public_data)
    monkeypatch.setattr(research_runs, "load_run_spec", lambda **kwargs: {
        "run_spec_hash": digest, "alias_zh": "本机运行配置",
    })
    with running_manager(state) as base_url, requests.Session() as client:
        def read(query):
            return client.get(
                f"{base_url}/api/run-specs/{digest}?{query}",
                headers={"Authorization": "Bearer user-token"}, timeout=5,
            )

        response = read("server_id=remote&port=8141")
        assert response.status_code == 200
        assert response.json()["run_spec"]["alias_zh"] == "远端运行配置"
        assert sent == [{
            "kind": "execution", "operation": "run-spec", "principal": "user@1",
            "payload": {"run_spec_hash": digest}, "delegated_user_token": "user-token",
        }]

        remote["run_spec"] = None
        assert read("server_id=remote").status_code == 404
        remote["source_server_id"] = "unexpected"
        assert read("server_id=remote").status_code == 503
        remote.update(source_server_id="remote", run_spec={"run_spec_hash": "b" * 64})
        assert read("server_id=remote").status_code == 503
        assert read("server_id=unknown").status_code == 403
        assert read("server_id=remote&server_id=local").status_code == 400
        assert read("server_id=local").json()["run_spec"]["alias_zh"] == "本机运行配置"
