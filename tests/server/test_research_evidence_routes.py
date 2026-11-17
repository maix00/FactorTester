from __future__ import annotations

from functools import partial

import pytest
import requests

import settings as Settings
from tests.scripts.test_worktree_manager_client_app import (
    authenticated_state,
    running_manager,
)


@pytest.fixture
def evidence_request(monkeypatch, tmp_path):
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", str(tmp_path / "catalog.db"))
    state = authenticated_state(tmp_path)
    state._sessions[state._token_hash("other-token")] = (
        "other@1", "user", float("inf"),
    )
    with running_manager(state) as base_url, requests.Session() as client:
        def request(method, path, *, token="user-token", **kwargs):
            client.cookies.clear()
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            return client.request(
                method, base_url + path, headers=headers, timeout=5, **kwargs,
            )
        yield request


def test_fragment_bound_evidence_http_workflow(evidence_request) -> None:
    post = partial(evidence_request, "POST")
    get = partial(evidence_request, "GET")

    retired = post("/api/research-evidence", json={})
    assert retired.status_code == 410

    source_response = post(
        "/api/research-evidence/sources",
        json={
            "source_kind": "terminal",
            "identity": {"execution_id": "exec-1"},
            "content_hash": "a" * 64,
            "audit": {"argv": ["python", "-V"], "returncode": 0},
        },
    )
    assert source_response.status_code == 201
    source = source_response.json()["source"]

    fragment_response = post(
        f"/api/research-evidence/sources/{source['source_ref']}/fragments",
        json={
            "selector": {
                "stream": "stdout",
                "line_range": {"start": 1, "end": 1},
            },
            "fragment_hash": "b" * 64,
            "title_zh": "版本输出",
            "summary_zh": "命令输出中的解释器版本",
            "preview": {"text": "Python 3.14"},
        },
    )
    assert fragment_response.status_code == 201
    fragment = fragment_response.json()["fragment"]

    evidence_response = post(
        "/api/research-evidence/compositions",
        json={
            "evidence_kind": "data_availability",
            "fragment_refs": [fragment["fragment_ref"]],
            "title_zh": "运行环境版本",
            "description_zh": "确认真实命令所使用的解释器版本",
            "claim_summary": "当前环境使用指定解释器版本",
            "applicability": {
                "source_refs": ["environment:gtht"],
                "contract_hash": "c" * 64,
                "methodology_hash": "d" * 64,
            },
            "identity_refs": {
                "contract_hash": "c" * 64,
                "methodology_hash": "d" * 64,
            },
            "limitations": ["只覆盖当前环境"],
            "conflicts": [],
        },
    )
    assert evidence_response.status_code == 201
    evidence_ref = evidence_response.json()["evidence"]["evidence_ref"]

    detail = get(f"/api/research-evidence/{evidence_ref}")
    assert detail.status_code == 200
    assert detail.json()["evidence"]["fragments"][0][
        "fragment_ref"
    ] == fragment["fragment_ref"]

    search = get(
        "/api/research-evidence/search",
        params={"source_kind": "terminal", "text": "运行环境"},
    )
    assert search.status_code == 200
    assert search.json()["result"]["items"][0][
        "evidence_ref"
    ] == evidence_ref

    proposal = post(
        "/api/research-evidence/tags/proposals",
        json={
            "title_zh": "运行环境",
            "description_zh": "用于检索解释器与运行环境证据",
            "created_by_profile_ref": "profile:maxa",
        },
    )
    assert proposal.status_code == 201
    token = proposal.json()["proposal"]["proposal_token"]
    created = post(
        "/api/research-evidence/tags",
        json={"proposal_token": token},
    )
    assert created.status_code == 201

    status_url = f"/api/research-evidence/{evidence_ref}/status"
    exclude = {
        "action": "exclude",
        "reason_zh": "该版本输出不再适用于当前运行环境",
        "operation_id": "exclude-old-environment",
    }
    assert post(status_url, token="", json=exclude).status_code == 401
    assert post(status_url, token="other-token", json=exclude).status_code == 404
    excluded = post(status_url, json=exclude)
    assert excluded.status_code == 200
    lifecycle = excluded.json()["lifecycle"]
    assert lifecycle["status"] == "excluded"
    assert post(status_url, json=exclude).json()["lifecycle"] == lifecycle
    assert get("/api/research-evidence/search").json()[
        "result"
    ]["items"] == []
    audit = get(
        "/api/research-evidence/search",
        params={"include_excluded": "1"},
    )
    assert audit.json()["result"]["items"][0][
        "lifecycle_status"
    ] == "excluded"
    linked_detail = get(f"/api/research-evidence/{evidence_ref}")
    assert linked_detail.status_code == 200
    assert linked_detail.json()["evidence"]["lifecycle"][
        "status"
    ] == "excluded"
    restored = post(status_url, json={
        "action": "restore",
        "reason_zh": "恢复对现有解释器版本的可见性",
        "operation_id": "restore-verified-environment",
    })
    assert restored.status_code == 200
    assert restored.json()["lifecycle"]["status"] == "active"
    assert get("/api/research-evidence/search").json()["result"]["items"][0][
        "evidence_ref"
    ] == evidence_ref
