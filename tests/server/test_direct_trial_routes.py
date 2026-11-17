from __future__ import annotations

import json
import time

import settings as Settings
from tools.data.sqlite.db import connect_sqlite

from tests.server.research_http_support import manager_research_request
from tests.server.trial_plan_fixtures import trial_plan


def test_direct_trial_plan_write_is_retired_and_historical_binding_is_readable(
    tmp_path, monkeypatch,
) -> None:
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "direct-plan.sqlite")
    run_spec_hash = "a" * 64
    legacy_plan = trial_plan(run_spec_hash)
    digest = "b" * 64
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE direct_trial_plans (
                owner TEXT NOT NULL, trial_plan_hash TEXT NOT NULL,
                trial_plan_id TEXT NOT NULL, trial_plan_version INTEGER NOT NULL,
                trial_plan_json TEXT NOT NULL, created_at REAL NOT NULL,
                PRIMARY KEY (owner, trial_plan_hash)
            )
            """
        )
        conn.execute(
            "INSERT INTO direct_trial_plans VALUES (?, ?, ?, ?, ?, ?)",
            (
                "owner-1", digest, legacy_plan["trial_plan_id"], 1,
                json.dumps(legacy_plan), time.time(),
            ),
        )
    with manager_research_request(tmp_path, owner="owner-1") as request:
        response = request("POST", "/api/trial-plans/direct", json={
            "trial_plan": trial_plan(run_spec_hash),
            "run_spec_hash": run_spec_hash,
            "trial_role": "selection",
            "comparison_id": "main-comparison",
        })
        assert response.status_code == 410
        assert "sample_use" in response.json()["error"]
        loaded = request("GET", "/api/trial-plans/direct/" + digest)

    assert loaded.status_code == 200
    assert loaded.json()["trial_plan"]["trial_plan_hash"] == (
        digest
    )
