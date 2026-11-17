from __future__ import annotations

import json
import hashlib
from pathlib import Path

import pytest
from flask import Flask

import server.modules.products.product_path_selection  # noqa: F401 - injects product resolver
import settings as Settings
from server.jobs.models import JobRecord, SchedulingEntitlement
from server.jobs.repository import JobRepository
from server.jobs.states import JobStatus
from server.modules.research import research_jobs, research_bp
from server.services import (
    factor_registry,
    research_configuration_snapshots,
    research_configurations,
    research_runs,
    research_workspaces,
)
from server.services.factor_revisions import _load_revision_definition
from tests.server.research_http_support import manager_research_request
from tools.migrations.research_configurations import storage as configuration_migration
from tools.data.sqlite.db import connect_sqlite
from tools.factors.factor_set_identity import freeze_factor_set_identity
from tools.factors.alias_validator import factor_formula_identity
from tools.factors.formula_identity import freeze_factor_identity


def test_grouped_ic_http_run_lifecycle_preserves_typed_provenance_and_hash(
    client, monkeypatch, tmp_path,
) -> None:
    """The grouped IC contract stays immutable across preview, submit, and retry."""
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    shared = payload["shared"]
    factor = _frozen_factor("MmRet|$F:5m")
    shared["factors"] = [factor]
    shared["temporary_objects"] = {
        "product_selections": [{
            "id": "product-scope:core8", "selected_paths": ["/canonical/products/core8"],
            "products": ["core8"],
        }],
    }
    payload["analyses"]["ic"] = {
        "schema_version": 2,
        "execution": {"settings": {}},
        "configuration_groups": [{
            "config_group_id": "cg-alpha",
            "product_scope_ref": "product-scope:core8",
            "factor_ref": factor["ref"],
            "horizon": {"sampling": "scale_aware"},
            "entry_delay_bars": 1,
            "methods": ["rank"],
            "return_price_basis": "next_open_to_open_adjusted",
        }],
    }
    _update(client, workspace, payload)
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
        "retention_mode": "full",
    }
    preview = client.post("/api/runs/preview", json=request_payload)
    assert preview.status_code == 200, preview.get_data(as_text=True)
    preview_json = preview.get_json()
    submitted = client.post("/api/runs", json=request_payload)
    assert submitted.status_code == 202, submitted.get_data(as_text=True)
    submitted_json = submitted.get_json()
    assert submitted_json["run"]["run_spec_hash"] == preview_json["run_spec_hash"]
    assert len(submitted_json["jobs"]) == 1
    job = JobRepository().require(submitted_json["jobs"][0]["job_id"], owner="alice")
    typed = job.job_spec["run_spec"]["typed_ic"]
    assert typed["group_provenance"][0]["config_group_id"] == "cg-alpha"
    assert typed["group_provenance"][0]["core_ref"].startswith("ic-core-request:v1:")
    core_request = typed["authoring_core_tests"][0]
    frozen_horizons = typed["resolved_horizons_by_request"][
        core_request["request_ref"]
    ][core_request["factor_refs"][0]]
    assert len(frozen_horizons) > 1
    from server.jobs.dispatch.research_runners import (
        _typed_ic_execution_payload,
    )
    projected = _typed_ic_execution_payload(job.job_spec)
    assert projected["forward_return_horizons"]["bases"] == [
        item["physical_frequency"] for item in frozen_horizons
    ]
    assert job.job_spec["product_selections"]["product-scope:core8"]["paths"] == [
        "/canonical/products/core8"
    ]
    assert job.job_spec["execution_plan"]["kind"] == "ic"

    called = []
    from server.jobs.ic_analysis import execution as ic
    monkeypatch.setattr(ic, "selection_from_request", lambda *a, **k: called.append(1))
    repository = JobRepository()
    repository.transition(job.job_id, "failed", expected="submitted", error={"code": "test"})
    rejected_retry = client.post(
        f"/api/jobs/{job.job_id}/retry",
        json={"performance_profile": {"kind": "cumulative_flow"}},
    )
    assert rejected_retry.status_code == 400
    assert rejected_retry.get_json()["code"] == "legacy_backtest_option_removed"
    retry = client.post(f"/api/jobs/{job.job_id}/retry")
    assert retry.status_code == 202, retry.get_data(as_text=True)
    retried = repository.require(retry.get_json()["job_id"], owner="alice")
    assert retried.job_spec["run_spec"]["typed_ic"] == typed
    assert called == []


def test_grouped_ic_scale_aware_horizon_uses_omitted_default_signal_frequency(
    client,
) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    factor = _frozen_factor("MmRet")
    payload["shared"]["factors"] = [factor]
    payload["shared"]["temporary_objects"] = {
        "product_selections": [{
            "id": "product-scope:daily",
            "selected_paths": ["/canonical/products/daily"],
            "products": ["daily"],
        }],
    }
    payload["analyses"]["ic"] = {
        "schema_version": 2,
        "execution": {"settings": {}},
        "configuration_groups": [{
            "config_group_id": "cg-daily",
            "product_scope_ref": "product-scope:daily",
            "factor_ref": factor["ref"],
            "horizon": {"sampling": "scale_aware"},
            "entry_delay_bars": 1,
            "methods": ["rank"],
            "return_price_basis": "next_open_to_open_adjusted",
        }],
    }
    _update(client, workspace, payload)

    response = client.post("/api/runs/preview", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    })

    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.get_json()["run_spec_hash"]


@pytest.fixture()
def client(tmp_path, monkeypatch):
    # Exercise the real admission path with the shared isolated Keycloak
    # adapter, instead of relying on the retired username-only Flask session.
    from flask import g, request
    from tests.server.test_server_admission import Keycloak, ISSUER, ORG, SERVER
    from server.identity import server_admission as admission
    from server.identity.realm_groups import organization_group_path

    class LifecycleKeycloak(Keycloak):
        def _get(self, path):
            if path == "users/subject-bob":
                return {"id": "subject-bob", "enabled": True,
                        "attributes": {"tr_identity_id": ["stable-bob"], "tr_organization_id": [ORG]}}
            return super()._get(path)
        def user_group_paths(self, subject):
            return self.groups if subject == "subject-bob" else super().user_group_paths(subject)
    provider = LifecycleKeycloak()
    provider.user["attributes"]["tr_identity_id"] = ["stable-alice"]
    identity = {"username": "alice", "keycloak_subject": "subject", "keycloak_issuer": ISSUER,
                "tr_identity_id": "stable-alice", "organization_id": ORG,
                "keycloak_groups": [organization_group_path(ORG) + "/levels/a"], "keycloak_roles": []}
    monkeypatch.setattr(admission, "oidc_settings", lambda: {
        "issuer": ISSUER, "roles_client_id": "tr-manager", "client_id": "tr-manager"})
    monkeypatch.setattr("server.identity.federation_identity_sync.manager_keycloak_admin_adapter",
                        lambda: provider)
    for name in ("PUBLIC_SERVER", "SERVER_ID", "MANAGED_ORGANIZATIONS"):
        monkeypatch.delenv("TRADERESEARCH_" + name, raising=False)
    monkeypatch.setenv("FACTORTESTER_PUBLIC_SERVER", "0")
    monkeypatch.setenv("FACTORTESTER_SERVER_ID", SERVER)
    monkeypatch.setenv("FACTORTESTER_MANAGED_ORGANIZATIONS", ORG)
    admission.clear_server_admission_cache()
    # These lifecycle fixtures use synthetic product identities. Real category
    # expansion and membership drift are covered by test_product_scope_snapshot.
    monkeypatch.setattr(
        "server.modules.products.product_category_paths.resolve_product_scope_paths",
        lambda paths, **kwargs: sorted(set(paths)),
    )
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", tmp_path / "research-jobs.sqlite")
    factor_sources = {
        family: f"""
from tools.data.types import DataColumn
from tools.factors import FactorFamily
from tools.factors import ColumnRef

class {family}(FactorFamily):
    @staticmethod
    def factor_expr():
        return ColumnRef(DataColumn.CLOSE)
"""
        for family in ("MmRet", "MmMADevRat")
    }
    monkeypatch.setattr(
        factor_registry,
        "load_public_factor_source",
        lambda factor_id: factor_sources.get(str(factor_id)),
    )
    # These lifecycle tests exercise freezing, retention, and retry behavior.
    # Capability resolution has its own focused tests and needs a real product
    # catalog/date range, so keep this fixture's planner deterministic.
    monkeypatch.setattr(
        research_jobs,
        "_capability_plans",
        lambda prepared, owner: [
            {"kind": kind, "resolved": {"data_requirements": []}}
            for kind in prepared["analyses"]
        ],
    )
    app = Flask(__name__)
    app.secret_key = "test"
    app.register_blueprint(research_bp)
    @app.before_request
    def _verified_keycloak_fixture():
        name = request.cookies.get("tr-test-principal", "alice")
        if name == "bob":
            g.keycloak_user_session = {**identity, "username": "bob", "keycloak_subject": "subject-bob",
                                       "tr_identity_id": "stable-bob"}
        else:
            g.keycloak_user_session = dict(identity)
        g.keycloak_access_token = "test-keycloak-token-" + name
    client = app.test_client()
    with client.session_transaction() as session:
        session["username"] = "alice"
    yield client
    admission.clear_server_admission_cache()


def _create_workspace(client):
    aliases = [
        "MmRet|$F:1d",
        "MmMADevRat|$F:1d|$Rev",
    ]
    response = client.post("/api/test-authoring/workspaces", json={
        "title": "multi factor research",
        "factors": [_frozen_factor(alias) for alias in aliases],
    })
    assert response.status_code == 201
    return response.get_json()["workspace"]


def _payload(workspace, *, n: str = "10d"):
    shared = dict(workspace["configuration"]["payload"]["shared"])
    shared["user_defined_shared_setting"] = {"enabled": True, "threshold": 1.25}
    return {
        "schema_version": 3,
        "shared": shared,
        "analyses": {
            "ic": {
                "execution": {"settings": {}},
                "factor_configs": [{"N": n}], "product_paths": ["core8_path"],
            },
            "backtest": {
                "execution": {"settings": {"user_defined_local_setting": "kept"}},
                "groups": [{
                    "id": "A1", "name": "A1", "splitCount": 5, "groupIndex": 1,
                    "factorAlias": "MmRet|$F:1d",
                    "product_path_selection_id": "core8",
                    "user_defined_group_setting": {"mode": "custom"},
                }],
                "ls_configs": [{
                    "id": "LS1", "longGroupId": "A1", "shortGroupId": "A5",
                    "user_defined_ls_setting": [1, 2, 3],
                }],
                "product_selections": {"core8": {"id": "core8", "selected_paths": ["core8_path"]}},
            },
            "factor_evaluation": {
                "execution": {"settings": {}}, "factor_alias": "MmRet|$F:1d",
            },
            "factor_type_analysis": {
                "execution": {"settings": {}}, "factor_alias": "MmRet|$F:1d",
            },
        },
        "ui": {"selected_tab": "ic"},
    }


def _update(client, workspace, payload):
    response = client.put(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/configuration",
        json={
            "expected_revision": workspace["configuration"]["revision"],
            "payload": payload,
        },
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    workspace["configuration"] = response.get_json()["configuration"]
    return workspace


def _frozen_factor(alias: str) -> dict:
    family_alias = alias.split("|", 1)[0]
    definition = _load_revision_definition(
        family_ref=f"public:{family_alias}",
        factor_aliases=[alias],
        owner="alice",
    )
    resolved = definition["resolved_factors"][0]
    return freeze_factor_identity(
        owner_ref="public",
        family_alias=family_alias,
        factor_alias=alias,
        family_formula_fingerprint=definition["family_formula_fingerprint"],
        self_formula_fingerprint=resolved["self_formula_fingerprint"],
        params=resolved["params"],
    )


@pytest.mark.parametrize("route", ["/api/runs/preview", "/api/runs"])
def test_mounted_time_tab_rejects_blank_window_before_run_creation(
    client, route,
) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    payload["ui"]["ic"] = {"mounted_tabs": ["test_template", "time"]}
    payload["analyses"]["ic"]["execution"]["settings"].update({
        "start_date": "",
        "end_date": "",
    })
    _update(client, workspace, payload)

    response = client.post(route, json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    })

    assert response.status_code == 422
    assert response.get_json()["code"] == "invalid_run_window"
    assert "start_date, end_date" in response.get_json()["error"]
    assert JobRepository().count_with_metadata(owner="alice") == 0


def _factor_set_descriptor(*aliases: str) -> dict:
    manifest = freeze_factor_set_identity(
        owner_ref="profile:maxa",
        set_id="run-subjects",
        alias="本次运行因子集合",
        members=[_frozen_factor(alias) for alias in aliases],
    )
    return {
        "target_ref": manifest["ref"],
        "manifest": manifest,
    }


def _inline_factor(tmp_path, source: str, alias: str) -> dict:
    source_file = tmp_path / f"{alias.split('|', 1)[0]}.py"
    source_file.write_text(source, encoding="utf-8")
    formula = factor_formula_identity(
        source_file=source_file,
        identity=alias,
        object_kind="factor",
        blob_hash=hashlib.sha256(source.encode()).hexdigest(),
    )
    return freeze_factor_identity(
        owner_ref="alice",
        family_alias=alias.split("|", 1)[0],
        factor_alias=formula["canonical_identity"],
        family_formula_fingerprint=formula["family_formula_fingerprint"],
        self_formula_fingerprint=formula["self_formula_fingerprint"],
        params=formula["params"],
    )


def test_workspace_has_one_mutable_configuration_not_revision_history(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    _update(client, workspace, _payload(workspace, n="20d"))

    reopened = client.get(f"/api/test-authoring/workspaces/{workspace['workspace_id']}").get_json()["workspace"]

    assert reopened["configuration"]["revision"] == 3
    assert reopened["configuration"]["payload"]["analyses"]["ic"]["factor_configs"] == [{"N": "20d"}]
    from tools.data.sqlite.db import connect_sqlite
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM research_configurations WHERE workspace_id=?",
            (workspace["workspace_id"],),
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_workspace_revisions'"
        ).fetchone() is None


def test_template_save_and_load_copy_the_same_configuration_schema(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    saved = client.post(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/configuration/templates",
        json={"name": "Core 8 template"},
    )
    template = saved.get_json()["template"]

    _update(client, workspace, _payload(workspace, n="20d"))
    loaded = client.post(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/configuration/load-template",
        json={
            "configuration_id": template["configuration_id"],
            "expected_revision": workspace["configuration"]["revision"],
        },
    )
    value = loaded.get_json()["configuration"]

    assert saved.status_code == 201
    assert value["payload"] == template["payload"]
    assert value["payload"]["shared"]["user_defined_shared_setting"]["threshold"] == 1.25
    assert value["payload"]["analyses"]["backtest"]["execution"]["settings"]["user_defined_local_setting"] == "kept"
    assert value["payload"]["analyses"]["backtest"]["groups"][0]["user_defined_group_setting"] == {"mode": "custom"}
    assert value["payload"]["analyses"]["backtest"]["ls_configs"][0]["user_defined_ls_setting"] == [1, 2, 3]
    assert value["source_configuration_id"] == template["configuration_id"]
    assert value["revision"] == 4


def test_legacy_templates_are_migrated_once_and_removed(client) -> None:
    legacy_rows = [("global", "MmRet", "", {
        "id": "legacy-1",
        "name": "legacy",
        "ff_alias": "MmRet",
        "snapshot": {
                "factor": "MmRet|$F:1d",
                "factor_candidates": [{"alias": "MmRet|$F:1d"}],
            "submissions": [{"id": "selection-1", "selected_paths": ["core8_path"]}],
            "group_settings": {"groups": [{
                "id": "A1", "testerId": "selection-1", "groupCount": 5,
                    "groupIndex": 0, "factorAlias": "MmRet|$F:1d",
            }]},
        },
    }), ("params", "", "MmRet", {
        "id": "legacy-params", "name": "__global_tpl_old__", "params_list": [{"N": "10d"}],
    }), ("time", "", "", {
        "id": "legacy-time", "name": "old time", "time_data": {"start_date": "2024-01-01"},
    })]
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE account_templates (
                username TEXT NOT NULL, kind TEXT NOT NULL, scope_key TEXT NOT NULL,
                ff_alias TEXT NOT NULL, template_id TEXT NOT NULL, sort_order INTEGER NOT NULL,
                name TEXT NOT NULL, item_ff_alias TEXT NOT NULL,
                payload_json TEXT NOT NULL, updated_at REAL NOT NULL,
                PRIMARY KEY (username, kind, scope_key, ff_alias, template_id)
            )
            """
        )
        for sort_order, (kind, scope_key, ff_alias, payload) in enumerate(legacy_rows):
            conn.execute(
                "INSERT INTO account_templates VALUES (?, ?, ?, ?, ?, ?, ?, '', ?, 1.0)",
                (
                    "alice", kind, scope_key, ff_alias, payload["id"], sort_order,
                    payload["name"], json.dumps(payload),
                ),
            )

    dry_run = configuration_migration.migrate_legacy_templates(apply=False)
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        assert conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_configurations'"
        ).fetchone() is None
    applied = configuration_migration.migrate_legacy_templates(apply=True)

    assert dry_run["scanned"] == 3 and dry_run["migrated"] == 1
    assert dry_run["retired_legacy_components"] == {"params": 1, "time": 1}
    assert applied["migrated"] == 1 and applied["errors"] == []
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        assert conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_templates'"
        ).fetchone() is None
    templates = research_configurations.list_templates(owner="alice")
    assert templates[0]["legacy_template_id"] == "MmRet:legacy-1"
    alias = "MmRet|$F:1d"
    assert "factor_families" not in templates[0]["payload"]["shared"]
    factor = templates[0]["payload"]["shared"]["factors"][0]
    assert factor["alias"] == alias
    assert factor["ref"].startswith("factor:v2:")
    assert templates[0]["payload"]["analyses"]["backtest"]["groups"][0]["splitCount"] == 5
    migrated_backtest = templates[0]["payload"]["analyses"]["backtest"]
    assert "factor" not in migrated_backtest and "factor_candidates" not in migrated_backtest
    assert "factor" not in migrated_backtest["execution"]["settings"]
    assert "factor_candidates" not in migrated_backtest["execution"]["settings"]
    assert migrated_backtest["groups"][0]["factor_candidate_refs"] == [
        factor["ref"],
    ]

    from server.manager.services.test_authoring import TestAuthoringService

    service = TestAuthoringService()
    root = "/api/test-authoring"
    listed = service.get(
        root + "/configuration-templates", owner="alice", query={"view": ["summary"]},
    ).payload
    assert listed["total"] == 1
    summary = listed["templates"][0]
    assert summary["configuration_id"] == templates[0]["configuration_id"]
    assert "payload" not in summary
    workspace = service.write("POST", root + "/workspaces", owner="alice", payload={}).payload["workspace"]
    loaded = service.write(
        "POST", f"{root}/workspaces/{workspace['workspace_id']}/configuration/load-template",
        owner="alice", payload={
            "configuration_id": summary["configuration_id"],
            "expected_template_revision": summary["revision"],
            "expected_revision": workspace["configuration"]["revision"],
        },
    ).payload["configuration"]
    assert loaded["payload"]["shared"]["factors"][0]["ref"] == factor["ref"]


def test_legacy_workspace_and_runs_require_then_apply_one_time_migration(client) -> None:
    draft = {
        "factor_alias": "MmRet|$F:1d",
        "group_settings": {"groups": []},
    }
    run_spec = {"workspace_id": "legacy-workspace", "workspace_revision": 3}
    run_raw = json.dumps(run_spec, sort_keys=True).encode()
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        conn.executescript(
            """
            CREATE TABLE research_workspaces (
                workspace_id TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL,
                title TEXT NOT NULL, factor_family_alias TEXT NOT NULL DEFAULT '',
                current_revision INTEGER NOT NULL, created_at REAL NOT NULL,
                updated_at REAL NOT NULL, deleted_at REAL
            );
            CREATE TABLE research_workspace_revisions (
                workspace_id TEXT NOT NULL, revision INTEGER NOT NULL,
                schema_version INTEGER NOT NULL, draft_json TEXT NOT NULL,
                created_at REAL NOT NULL, PRIMARY KEY (workspace_id, revision)
            );
            CREATE TABLE research_runs (
                run_id TEXT PRIMARY KEY, owner TEXT NOT NULL, workspace_id TEXT NOT NULL,
                workspace_revision INTEGER NOT NULL, kind TEXT NOT NULL,
                lifecycle_policy TEXT NOT NULL, run_spec_version INTEGER NOT NULL,
                run_spec_hash TEXT NOT NULL, run_spec_json TEXT NOT NULL, created_at REAL NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO research_workspaces VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)",
            ("legacy-workspace", "alice", "single_factor", "Legacy", "MmRet", 3, 1.0, 2.0),
        )
        conn.execute(
            "INSERT INTO research_workspace_revisions VALUES (?, ?, ?, ?, ?)",
            ("legacy-workspace", 3, 1, json.dumps(draft), 2.0),
        )
        conn.execute(
            "INSERT INTO research_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "legacy-run", "alice", "legacy-workspace", 3, "single_factor", "durable", 1,
                hashlib.sha256(run_raw).hexdigest(), run_raw.decode(), 3.0,
            ),
        )

    with pytest.raises(RuntimeError, match="migrate_research_configurations"):
        research_workspaces.load_workspace(workspace_id="legacy-workspace", owner="alice")
    with pytest.raises(RuntimeError, match="migrate_research_configurations"):
        research_runs.load_run(run_id="legacy-run", owner="alice")

    dry_run = configuration_migration.migrate_legacy_workspaces_and_runs(apply=False)
    applied = configuration_migration.migrate_legacy_workspaces_and_runs(apply=True)

    assert dry_run["legacy_workspace_schema"] is True
    assert dry_run["legacy_run_schema"] is True
    assert applied["workspace_configurations_created"] == 1
    workspace = research_workspaces.load_workspace(workspace_id="legacy-workspace", owner="alice")
    run = research_runs.load_run(run_id="legacy-run", owner="alice")
    assert workspace is not None
    assert workspace["configuration"]["revision"] == 1
    assert workspace["configuration"]["payload"]["shared"]["factors"][0]["alias"] == draft["factor_alias"]
    assert run is not None
    assert run["configuration_id"] == workspace["configuration"]["configuration_id"]
    assert run["configuration_revision"] == 1
    assert run["run_spec"]["workspace_revision"] == 3
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        assert conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_workspace_revisions'"
        ).fetchone() is None


def test_run_freezes_configuration_while_workspace_keeps_editing(client, tmp_path) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))

    submitted = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    }).get_json()
    _update(client, workspace, _payload(workspace, n="20d"))

    with manager_research_request(tmp_path, owner="alice") as request:
        response = request("GET", f"/api/runs/{submitted['run_id']}")
    assert response.status_code == 200
    frozen = response.json()["run"]
    assert frozen["configuration_revision"] == 2
    assert frozen["run_spec"]["configuration"]["analyses"]["ic"]["factor_configs"] == [{"N": "10d"}]


def test_unsubmitted_workspace_can_be_deleted_without_touching_other_tabs(client) -> None:
    first = _create_workspace(client)
    second = _create_workspace(client)

    response = client.delete(f"/api/test-authoring/workspaces/{first['workspace_id']}")

    assert response.status_code == 200
    assert response.get_json()["deleted"] is True
    assert client.get(f"/api/test-authoring/workspaces/{first['workspace_id']}").status_code == 404
    assert client.get(f"/api/test-authoring/workspaces/{second['workspace_id']}").status_code == 200


def test_workspace_delete_preserves_immutable_snapshot_evidence(client) -> None:
    workspace = _create_workspace(client)
    configuration = workspace["configuration"]
    snapshot = client.post(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/configuration-snapshots",
        json={
            "source_workspace_id": workspace["workspace_id"],
            "source_configuration_id": configuration["configuration_id"],
            "source_configuration_revision": configuration["revision"],
            "name": "frozen preview",
        },
    )
    assert snapshot.status_code == 201

    response = client.delete(f"/api/test-authoring/workspaces/{workspace['workspace_id']}")

    assert response.status_code == 200
    assert response.get_json() == {"success": True, "deleted": True}
    assert client.get(f"/api/test-authoring/workspaces/{workspace['workspace_id']}").status_code == 404
    snapshots = research_configuration_snapshots.list_snapshots(
        owner="alice", workspace_id=workspace["workspace_id"],
    )
    assert len(snapshots) == 1
    assert snapshots[0]["name"] == "frozen preview"


def test_run_preview_matches_submission_without_persisting(client, monkeypatch) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    payload["analyses"]["backtest"]["execution"]["settings"].update({
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
    })
    _update(client, workspace, payload)
    planned_hashes = []

    def plan(prepared, owner):
        planned_hashes.append(research_runs.hash_run_spec(prepared["run_spec"]))
        return [
            {"kind": kind, "resolved": {"data_requirements": []}}
            for kind in prepared["analyses"]
        ]

    monkeypatch.setattr(
        research_jobs,
        "_capability_plans",
        plan,
    )
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
        "retention_mode": "summary",
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
    }

    preview = client.post(
        "/api/runs/preview",
        json=request_payload,
    )

    assert preview.status_code == 200, preview.get_data(as_text=True)
    preview_payload = preview.get_json()
    assert preview_payload["success"] is True
    assert len(preview_payload["run_spec_hash"]) == 64
    assert preview_payload["run_spec_version"] == 4
    assert preview_payload["frozen_factors"]
    assert all(
        "source_code" not in manifest
        and "tree_repr" not in manifest
        and "math_expr" not in manifest
        for manifest in preview_payload["frozen_factors"]
    )
    assert JobRepository().list(owner="alice") == []
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        assert conn.execute(
            """
            SELECT COUNT(*) FROM sqlite_master
            WHERE type='table' AND name='research_runs'
            """
        ).fetchone()[0] == 0

    submitted = client.post("/api/runs", json=request_payload)

    assert submitted.status_code == 202, submitted.get_data(as_text=True)
    run = submitted.get_json()["run"]
    assert preview_payload["run_spec_hash"] == run["run_spec_hash"]
    assert preview_payload["frozen_factors"] == (
        run["run_spec"]["configuration"]["shared"]["factors"]
    )
    assert preview_payload["configuration_fingerprint"] == (
        run["run_spec"]["configuration_fingerprint"]
    )
    assert planned_hashes == [
        preview_payload["run_spec_hash"], preview_payload["run_spec_hash"],
    ]
    jobs = JobRepository().list(owner="alice", run_id=run["run_id"])
    assert {job.kind for job in jobs} == {"ic"}
    for job in jobs:
        assert job.run_spec_hash == run["run_spec_hash"]
        assert job.job_spec["run_spec"] == run["run_spec"]


def test_run_capability_preview_is_read_only(client, monkeypatch) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    payload["analyses"]["backtest"]["execution"]["settings"].update({
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
    })
    _update(client, workspace, payload)
    monkeypatch.setattr(
        research_jobs,
        "_capability_plans",
        lambda _prepared, owner: [{
            "kind": "ic",
            "resolved": {
                "data_requirements": [{
                    "product": "AG.SHF",
                    "frequency": "DAY1",
                    "data_source": "Local",
                }],
            },
            "resolved_hash": "plan-hash",
            "notices": [],
        }],
    )
    response = client.post("/api/runs/capability-preview", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    })

    assert response.status_code == 200, response.get_data(as_text=True)
    value = response.get_json()
    assert value["success"] is True
    assert value["capability"] is True
    assert value["data_requirements"]
    assert value["plans"][0]["kind"] == "ic"
    assert JobRepository().list(owner="alice") == []


def test_run_capability_preview_accepts_origin_manager_frozen_context(
    client, monkeypatch,
) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    }
    context = research_jobs.prepare_manager_run_context(
        request_payload, owner="alice",
    )
    monkeypatch.setattr(
        research_configurations,
        "load_workspace_configuration",
        lambda **_values: pytest.fail(
            "the executor must not load the origin workspace database"
        ),
    )
    monkeypatch.setattr(
        research_jobs,
        "_capability_plans",
        lambda _prepared, owner: [{
            "kind": "ic",
            "resolved": {"data_requirements": []},
            "resolved_hash": "portable-plan",
            "notices": [],
        }],
    )

    response = client.post("/api/runs/capability-preview", json={
        **request_payload,
        research_jobs.MANAGER_RUN_CONTEXT_KEY: context,
    })

    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.get_json()["plans"][0]["resolved_hash"] == "portable-plan"
    assert JobRepository().list(owner="alice") == []


def test_frozen_manager_context_carries_canonical_factor_source_to_executor(
    client, monkeypatch,
) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    }
    context = research_jobs.prepare_manager_run_context(
        request_payload, owner="alice",
    )

    # The executor deliberately has no local canonical source registry.  It
    # must use the exact source frozen by the origin Manager for this Run.
    monkeypatch.setattr(
        factor_registry,
        "load_public_factor_source",
        lambda _factor_id: None,
    )

    response = client.post("/api/runs/capability-preview", json={
        **request_payload,
        research_jobs.MANAGER_RUN_CONTEXT_KEY: context,
    })

    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.get_json()["capability"] is True


def test_frozen_manager_context_rejects_tampered_factor_source(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    }
    context = research_jobs.prepare_manager_run_context(
        request_payload, owner="alice",
    )
    sources = context["prepared"]["portable_factor_sources"]
    assert sources
    sources[0]["source_code"] = sources[0]["source_code"].replace(
        "DataColumn.CLOSE", "DataColumn.OPEN",
    )

    response = client.post("/api/runs/capability-preview", json={
        **request_payload,
        research_jobs.MANAGER_RUN_CONTEXT_KEY: context,
    })

    assert response.status_code == 400
    assert response.get_json()["code"] == "invalid_manager_run_context"


def test_run_submission_accepts_origin_manager_frozen_context(
    client, monkeypatch,
) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
        "task_name": "federated IC smoke",
    }
    context = research_jobs.prepare_manager_run_context(
        request_payload, owner="alice",
    )
    monkeypatch.setattr(
        research_configurations,
        "load_workspace_configuration",
        lambda **_values: pytest.fail(
            "the executor must not load the origin workspace database"
        ),
    )

    response = client.post("/api/runs", json={
        **request_payload,
        research_jobs.MANAGER_RUN_CONTEXT_KEY: context,
    })

    assert response.status_code == 202, response.get_data(as_text=True)
    value = response.get_json()
    assert value["run"]["run_spec_hash"] == context["run_spec_hash"]
    jobs = JobRepository().list(owner="alice", run_id=value["run_id"])
    assert len(jobs) == 1
    assert jobs[0].summary()["task_name"] == "federated IC smoke"


def test_frozen_manager_context_persists_source_for_remote_execution(
    client, monkeypatch,
) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
        "task_name": "portable source IC",
    }
    context = research_jobs.prepare_manager_run_context(
        request_payload, owner="alice",
    )
    monkeypatch.setattr(
        factor_registry,
        "load_public_factor_source",
        lambda _factor_id: None,
    )

    response = client.post("/api/runs", json={
        **request_payload,
        research_jobs.MANAGER_RUN_CONTEXT_KEY: context,
    })

    assert response.status_code == 202, response.get_data(as_text=True)
    job = JobRepository().list(
        owner="alice", run_id=response.get_json()["run_id"],
    )[0]
    assert job.summary()["factor_source_policy"]["scope_status"] == "available"
    scope_id = str(job.job_spec["transient_factor_source_scope_id"])
    with factor_registry.transient_factor_source_scope(
        scope_id, owner="alice",
    ):
        source = factor_registry.resolve_factor_family_source(
            "public:MmRet", username="alice",
        )
    assert source["canonical_family_ref"] == "public:MmRet"
    assert "class MmRet" in source["source_code"]
    retained = [
        item for item in JobRepository().list_artifacts(
            job_id=job.job_id, owner="alice",
        )
        if item["artifact_kind"] == "factor_source"
    ]
    assert len(retained) == 2

    repository = JobRepository()
    repository.transition(job.job_id, "planning")
    repository.transition(
        job.job_id,
        "failed",
        expected="planning",
        error={"code": "retry_portable_source", "message": "test retry"},
    )
    retry = client.post(f"/api/jobs/{job.job_id}/retry")
    assert retry.status_code == 202, retry.get_data(as_text=True)
    retried = repository.require(retry.get_json()["job_id"], owner="alice")
    with factor_registry.transient_factor_source_scope(
        str(retried.job_spec["transient_factor_source_scope_id"]),
        owner="alice",
    ):
        retried_source = factor_registry.resolve_factor_family_source(
            "public:MmRet", username="alice",
        )
    assert "class MmRet" in retried_source["source_code"]


def test_manager_run_context_rejects_tampered_runspec(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    }
    context = research_jobs.prepare_manager_run_context(
        request_payload, owner="alice",
    )
    context["prepared"]["run_spec"]["workspace_id"] = "tampered"

    response = client.post("/api/runs/capability-preview", json={
        **request_payload,
        research_jobs.MANAGER_RUN_CONTEXT_KEY: context,
    })

    assert response.status_code == 400
    assert response.get_json()["code"] == "invalid_manager_run_context"


def test_missing_or_empty_outputs_do_not_generate_ic_defaults(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    }

    implicit = client.post("/api/runs/preview", json=request_payload)
    explicit = client.post("/api/runs/preview", json={
        **request_payload, "output_requests": [],
    })

    assert implicit.status_code == 200
    assert implicit.get_json()["output_requests"] == []
    assert explicit.status_code == 200
    assert explicit.get_json()["output_requests"] == []


def test_removed_performance_profile_is_rejected_for_backtest(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic", "backtest"],
    }
    profiled = client.post("/api/runs/preview", json={
        **request_payload,
        "performance_profile": {
            "kind": "cumulative_flow",
            "min_total_ms": 25,
        },
    })
    assert profiled.status_code == 400
    assert profiled.get_json()["code"] == "legacy_backtest_option_removed"

    response = client.post("/api/runs", json={
        **request_payload,
        "performance_profile": {"kind": "cumulative_flow", "min_total_ms": 25},
    })
    assert response.status_code == 400
    assert response.get_json()["code"] == "legacy_backtest_option_removed"
    assert JobRepository().list(owner="alice") == []


def test_removed_margin_execution_profile_is_rejected_for_backtest(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic", "backtest"],
    }
    profiled = client.post("/api/runs/preview", json={
        **request_payload,
        "margin_execution_profile": {"kind": "cumulative"},
    })
    assert profiled.status_code == 400
    assert profiled.get_json()["code"] == "legacy_backtest_option_removed"

    response = client.post("/api/runs", json={
        **request_payload,
        "margin_execution_profile": {"kind": "cumulative"},
    })
    assert response.status_code == 400
    assert response.get_json()["code"] == "legacy_backtest_option_removed"
    assert JobRepository().list(owner="alice") == []


@pytest.mark.parametrize("value", [False, True])
def test_removed_step_mode_is_rejected_even_when_disabled(client, value) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
        "step_mode": value,
    }

    for path in ("/api/runs/preview", "/api/runs"):
        response = client.post(path, json=request_payload)
        assert response.status_code == 400
        assert response.get_json()["code"] == "legacy_backtest_option_removed"
    assert JobRepository().list(owner="alice") == []


def test_run_submission_accepts_sample_use_without_a_trial_plan(
    client, monkeypatch,
) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    monkeypatch.setattr(
        research_runs,
        "derive_sample_identity_or_none",
        lambda _run_spec: {
            "sample_hash": "a" * 64,
            "sample_start": "2024-01-01",
            "sample_end": "2024-12-31",
            "universe_hash": "b" * 64,
            "design_context_hash": "c" * 64,
            "universe_membership_assurance": "not_proven",
            "universe_members": [],
            "authority": "test_fixture",
            "limitations": [],
        },
    )
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    }
    preview = client.post("/api/runs/preview", json=request_payload).get_json()
    sample_use = {
        "schema_version": 1,
        "purpose": "validation",
        "protection": "open",
    }
    submitted = client.post("/api/runs", json={
        **request_payload,
        "sample_use": sample_use,
    })

    assert submitted.status_code == 202, submitted.get_data(as_text=True)
    run = submitted.get_json()["run"]
    assert run["run_spec_hash"] == preview["run_spec_hash"]
    assert "trial_plan_hash" not in run
    assert run["sample_use"]["purpose"] == "validation"
    assert run["sample_use"]["sample_use_hash"]
    assert not any("graph" in key for key in run)


def test_run_submission_retires_trial_binding_payload(client) -> None:
    response = client.post("/api/runs", json={"trial_binding": {}})
    assert response.status_code == 410
    assert "sample_use" in response.get_json()["error"]


def test_run_spec_freezes_one_exact_multi_factor_set_subject(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    descriptor = _factor_set_descriptor(
        "MmRet|$F:1d",
        "MmMADevRat|$F:1d|$Rev",
    )

    response = client.post("/api/runs/preview", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
        "factor_subject_descriptors": [descriptor],
    })

    assert response.status_code == 200, response.get_data(as_text=True)
    payload = response.get_json()
    assert payload["factor_subject_descriptors"] == [{
        "target_ref": descriptor["target_ref"],
        "member_fingerprint": descriptor["manifest"]["identity"][
            "member_fingerprint"
        ],
        "member_count": 2,
        "authority": "formula_manifest",
    }]


def test_legacy_backtest_preview_rejects_transient_profile_screen_without_job(
    client, monkeypatch, tmp_path,
) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    source = '''
from tools.factors import FactorFamily
from tools.parameters import DataColumnParam, WindowParam

class ProfileScreen(FactorFamily):
    source_freq = "1m"

    @staticmethod
    def factor_expr():
        return DataColumnParam("TO", default_value="TO").rolling(
            WindowParam("N", default_value="20d")
        ).mean().cs_ordinal_rank(ascending=False)
'''
    factor = _inline_factor(tmp_path, source, "ProfileScreen|N:20d")
    payload["analyses"]["backtest"]["execution"]["settings"].update({
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
    })
    payload["shared"]["factors"].append(factor)
    payload["analyses"]["backtest"]["groups"][0]["factor_candidate_refs"] = [
        factor["ref"]
    ]
    payload["analyses"]["backtest"]["groups"][0]["factorRoleBindings"] = {
        "screen": factor["ref"],
    }
    payload["analyses"]["backtest"]["groups"][0]["screen_rule"] = "lte"
    payload["analyses"]["backtest"]["groups"][0]["screen_upper"] = 12
    _update(client, workspace, payload)
    monkeypatch.setattr(
        research_jobs,
        "_capability_plans",
        lambda prepared, owner: [
            {"kind": kind, "resolved": {"data_requirements": []}}
            for kind in prepared["analyses"]
        ],
    )
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
        "start_date": "2024-01-01",
        "end_date": "2024-12-31",
        "transient_factor_sources": [{
            "path": "custom_factors/ProfileScreen.py",
            "source_code": source,
        }],
    }
    prepared = research_jobs._prepare_local_research_run_request(
        request_payload, owner="alice",
    )
    policy = prepared["run_spec"]["factor_source_policy"]
    assert policy["mode"] == "transient_run_source"
    assert policy["files"][0]["factor_id"] == "ProfileScreen"
    assert "source_code" not in policy["files"][0]
    response = client.post("/api/runs/preview", json=request_payload)

    assert response.status_code == 400
    assert response.get_json()["code"] == "legacy_backtest_unavailable"
    assert JobRepository().list(owner="alice") == []
    configuration = client.get(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/configuration"
    ).get_json()["configuration"]["payload"]
    assert any(
        item.get("ref") == factor["ref"]
        for item in configuration["shared"]["factors"]
    )


def test_legacy_backtest_rejects_transient_factor_source_without_retention(
    client,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    source = '''
from tools.factors import FactorFamily
from tools.parameters import DataColumnParam, WindowParam

class ProfileScreen(FactorFamily):
    desc = "临时筛选因子"
    source_freq = "1m"

    @staticmethod
    def factor_expr():
        return DataColumnParam("TO", default_value="TO").rolling(
            WindowParam("N", default_value="20d")
        ).mean().cs_ordinal_rank(ascending=False)
'''
    factor = _inline_factor(tmp_path, source, "ProfileScreen|N:20d")
    created = client.post("/api/test-authoring/workspaces", json={
        "title": "transient factor inputs",
        "factor_families": [{"alias": "ProfileScreen"}],
        "factors": [factor],
    })
    assert created.status_code == 201
    workspace = created.get_json()["workspace"]
    payload = _payload(workspace)
    payload["analyses"]["backtest"]["groups"][0]["factor_candidate_refs"] = [
        factor["ref"]
    ]
    payload["analyses"]["backtest"]["groups"][0]["factorRoleBindings"] = {
        "screen": factor["ref"],
    }
    payload["analyses"]["backtest"]["groups"][0]["screen_rule"] = "lte"
    payload["analyses"]["backtest"]["groups"][0]["screen_upper"] = 12
    _update(client, workspace, payload)
    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
        "transient_factor_sources": [{
            "path": "custom_factors/ProfileScreen.py",
            "source_code": source,
        }],
    })

    assert response.status_code == 400
    assert response.get_json()["code"] == "legacy_backtest_unavailable"
    assert JobRepository().list(owner="alice") == []
    assert list((tmp_path / "artifacts").rglob("ProfileScreen.py")) == []


def test_legacy_backtest_rejects_factor_source_before_retry_scope_creation(
    client,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    source = '''
from tools.factors import FactorFamily
from tools.parameters import DataColumnParam, WindowParam

class ProfileScreen(FactorFamily):
    desc = "临时筛选因子"
    source_freq = "1m"

    @staticmethod
    def factor_expr():
        return DataColumnParam("TO", default_value="TO").rolling(
            WindowParam("N", default_value="20d")
        ).mean().cs_ordinal_rank(ascending=False)
'''
    factor = _inline_factor(tmp_path, source, "ProfileScreen|N:20d")
    created = client.post("/api/test-authoring/workspaces", json={
        "title": "retry retained source",
        "factor_families": [{"alias": "ProfileScreen"}],
        "factors": [factor],
    })
    workspace = created.get_json()["workspace"]
    payload = _payload(workspace)
    group = payload["analyses"]["backtest"]["groups"][0]
    group["factor_candidate_refs"] = [factor["ref"]]
    group["factorRoleBindings"] = {"screen": factor["ref"]}
    group["screen_rule"] = "lte"
    group["screen_upper"] = 12
    _update(client, workspace, payload)
    submitted = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
        "transient_factor_sources": [{
            "path": "custom_factors/ProfileScreen.py",
            "source_code": source,
        }],
    })
    assert submitted.status_code == 400
    assert submitted.get_json()["code"] == "legacy_backtest_unavailable"
    assert JobRepository().list(owner="alice") == []
    assert list((tmp_path / "artifacts").rglob("ProfileScreen.py")) == []


def test_legacy_backtest_rejects_before_input_copy_or_attempt_creation(
    client,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    source = '''
from tools.factors import FactorFamily
from tools.parameters import DataColumnParam, WindowParam

class ProfileScreen(FactorFamily):
    source_freq = "1m"

    @staticmethod
    def factor_expr():
        return DataColumnParam("TO", default_value="TO").rolling(
            WindowParam("N", default_value="20d")
        ).mean()
'''
    factor = _inline_factor(tmp_path, source, "ProfileScreen|N:20d")
    created = client.post("/api/test-authoring/workspaces", json={
        "title": "retry input copy failure",
        "factor_families": [{"alias": "ProfileScreen"}],
        "factors": [factor],
    })
    workspace = created.get_json()["workspace"]
    payload = _payload(workspace)
    payload["analyses"]["backtest"]["groups"][0]["factorAlias"] = (
        "ProfileScreen|N:20d"
    )
    _update(client, workspace, payload)
    submitted = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
        "transient_factor_sources": [{
            "path": "custom_factors/ProfileScreen.py",
            "source_code": source,
        }],
    })
    assert submitted.status_code == 400
    assert submitted.get_json()["code"] == "legacy_backtest_unavailable"
    assert JobRepository().list(owner="alice") == []
    assert list((tmp_path / "artifacts").rglob("ProfileScreen.py")) == []


def test_legacy_backtest_rejects_strategy_hook_without_retention(
    client,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    factor_source = '''
from tools.factors import FactorFamily
from tools.parameters import DataColumnParam, WindowParam

class ProfileScreen(FactorFamily):
    source_freq = "1m"

    @staticmethod
    def factor_expr():
        return DataColumnParam("TO", default_value="TO").rolling(
            WindowParam("N", default_value="20d")
        ).mean()
'''
    factor = _inline_factor(
        tmp_path, factor_source, "ProfileScreen|N:20d",
    )
    created = client.post("/api/test-authoring/workspaces", json={
        "title": "strategy hook inputs",
        "factor_families": [{"alias": "ProfileScreen"}],
        "factors": [factor],
    })
    workspace = created.get_json()["workspace"]
    payload = _payload(workspace)
    payload["shared"] = dict(workspace["configuration"]["payload"]["shared"])
    payload["analyses"]["backtest"]["groups"][0]["factorAlias"] = (
        "ProfileScreen|N:20d"
    )
    _update(client, workspace, payload)
    source = """\
class IntradayGate:
    def on_bar(self, context):
        return None
"""

    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
        "strategy_specs": [{
            "source": "profile:strategies/hooks/intraday_gate.py",
            "strategy_id": "intraday_gate",
            "entrypoint": "IntradayGate",
        }],
        "transient_strategy_sources": [{
            "path": "strategies/hooks/intraday_gate.py",
            "source_code": source,
        }],
        "transient_factor_sources": [{
            "path": "custom_factors/ProfileScreen.py",
            "source_code": factor_source,
        }],
    })

    assert response.status_code == 400
    assert response.get_json()["code"] == "legacy_backtest_unavailable"
    assert JobRepository().list(owner="alice") == []
    assert list((tmp_path / "artifacts").rglob("intraday_gate.py")) == []


def test_legacy_backtest_rejects_run_dependency_without_retention(
    client,
    monkeypatch,
    tmp_path,
) -> None:
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    dependency = {
        "path": "strategy-configs/dynamic-hold.yaml",
        "content": "target_leverage: 0.4\nmax_leverage: 0.5\n",
        "content_type": "application/yaml",
        "title_zh": "动态持仓参数",
        "purpose": "strategy_configuration",
        "analyses": ["backtest"],
    }
    submitted = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
        "run_input_dependencies": [dependency],
    })

    assert submitted.status_code == 400
    assert submitted.get_json()["code"] == "legacy_backtest_unavailable"
    assert JobRepository().list(owner="alice") == []
    assert list((tmp_path / "artifacts").rglob("dynamic-hold.yaml")) == []


def test_configuration_snapshot_preview_and_submit_freeze_same_runspec(
    client,
) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace, n="10d"))
    source = workspace["configuration"]
    response = client.post(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/"
        "configuration-snapshots",
        json={
            "source_workspace_id": workspace["workspace_id"],
            "source_configuration_id": source["configuration_id"],
            "source_configuration_revision": source["revision"],
            "name": "day-session",
        },
    )
    assert response.status_code == 201
    snapshot = response.get_json()["snapshot"]
    _update(client, workspace, _payload(workspace, n="20d"))
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_snapshot_id": snapshot["snapshot_id"],
        "configuration_snapshot_revision": snapshot["snapshot_revision"],
        "analyses": ["ic"],
        "retention_mode": "summary",
    }

    preview = client.post("/api/runs/preview", json=request_payload)
    assert preview.status_code == 200, preview.get_data(as_text=True)
    preview_value = preview.get_json()
    assert preview_value["configuration_snapshot"] == {
        "snapshot_id": snapshot["snapshot_id"],
        "snapshot_revision": 1,
        "fingerprint": snapshot["fingerprint"],
        "source_provenance": snapshot["source_provenance"],
    }

    submitted = client.post("/api/runs", json=request_payload)
    assert submitted.status_code == 202, submitted.get_data(as_text=True)
    run = submitted.get_json()["run"]
    assert run["run_spec_hash"] == preview_value["run_spec_hash"]
    assert run["configuration_id"] == snapshot["snapshot_id"]
    assert run["configuration_revision"] == 1
    assert run["run_spec"]["configuration"]["analyses"]["ic"][
        "factor_configs"
    ] == [{"N": "10d"}]


def test_configuration_snapshot_rejects_wrong_scope_stale_or_deleted(
    client,
) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    source = workspace["configuration"]
    snapshot = client.post(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/"
        "configuration-snapshots",
        json={
            "source_configuration_id": source["configuration_id"],
            "source_configuration_revision": source["revision"],
            "name": "frozen",
        },
    ).get_json()["snapshot"]
    other = _create_workspace(client)
    base = {
        "configuration_snapshot_id": snapshot["snapshot_id"],
        "configuration_snapshot_revision": 1,
        "analyses": ["ic"],
    }
    assert client.post("/api/runs/preview", json={
        **base,
        "workspace_id": other["workspace_id"],
    }).status_code == 404
    assert client.post("/api/runs/preview", json={
        **base,
        "workspace_id": workspace["workspace_id"],
        "configuration_snapshot_revision": 2,
    }).status_code == 409

    client.set_cookie("tr-test-principal", "bob")
    assert client.post("/api/runs/preview", json={
        **base,
        "workspace_id": workspace["workspace_id"],
    }).status_code == 404
    client.set_cookie("tr-test-principal", "alice")
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        conn.execute(
            "UPDATE research_configuration_snapshots "
            "SET deleted_at=1 WHERE snapshot_id=?",
            (snapshot["snapshot_id"],),
        )
    assert client.post("/api/runs/preview", json={
        **base,
        "workspace_id": workspace["workspace_id"],
    }).status_code == 404


def test_configuration_snapshot_selection_adds_one_select(
    client,
    monkeypatch,
) -> None:
    workspace = _create_workspace(client)
    source = workspace["configuration"]
    snapshot = client.post(
        f"/api/test-authoring/workspaces/{workspace['workspace_id']}/"
        "configuration-snapshots",
        json={
            "source_configuration_id": source["configuration_id"],
            "source_configuration_revision": source["revision"],
            "name": "one-read",
        },
    ).get_json()["snapshot"]
    statements: list[str] = []
    real_connect = research_configuration_snapshots.connect_sqlite

    def traced_connect(path):
        conn = real_connect(path)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(
        research_configuration_snapshots,
        "connect_sqlite",
        traced_connect,
    )
    loaded = research_configuration_snapshots.load_snapshot(
        owner="alice",
        workspace_id=workspace["workspace_id"],
        snapshot_id=snapshot["snapshot_id"],
        expected_revision=1,
    )
    assert loaded["snapshot_id"] == snapshot["snapshot_id"]
    statements = [
        statement for statement in statements
        if statement.lstrip().upper().startswith(
            ("SELECT", "INSERT", "UPDATE", "DELETE", "CREATE")
        )
    ]
    assert len(statements) == 1
    assert statements[0].lstrip().upper().startswith("SELECT")


def test_configuration_snapshot_copies_owned_source_into_target_workspace(
    client,
) -> None:
    source_workspace = _create_workspace(client)
    _update(
        client,
        source_workspace,
        _payload(source_workspace, n="30d"),
    )
    target_workspace = _create_workspace(client)
    source = source_workspace["configuration"]
    response = client.post(
        f"/api/test-authoring/workspaces/{target_workspace['workspace_id']}/"
        "configuration-snapshots",
        json={
            "source_workspace_id": source_workspace["workspace_id"],
            "source_configuration_id": source["configuration_id"],
            "source_configuration_revision": source["revision"],
            "name": "night-session",
        },
    )
    assert response.status_code == 201
    snapshot = response.get_json()["snapshot"]
    assert snapshot["workspace_id"] == target_workspace["workspace_id"]
    assert snapshot["source_provenance"]["workspace_id"] == (
        source_workspace["workspace_id"]
    )
    assert snapshot["payload"]["analyses"]["ic"]["factor_configs"] == [
        {"N": "30d"}
    ]
    listed = client.get(
        f"/api/test-authoring/workspaces/{target_workspace['workspace_id']}/"
        "configuration-snapshots"
    ).get_json()["snapshots"]
    assert [item["snapshot_id"] for item in listed] == [
        snapshot["snapshot_id"]
    ]
    preview = client.post("/api/runs/preview", json={
        "workspace_id": target_workspace["workspace_id"],
        "configuration_snapshot_id": snapshot["snapshot_id"],
        "configuration_snapshot_revision": 1,
        "analyses": ["ic"],
    })
    assert preview.status_code == 200, preview.get_data(as_text=True)
    run_spec = preview.get_json()["report_projection"]["run_spec"][
        "complete_parameters"
    ]
    assert run_spec["workspace_id"] == target_workspace["workspace_id"]
    assert run_spec["configuration_snapshot"]["source_provenance"][
        "workspace_id"
    ] == source_workspace["workspace_id"]


def test_run_revalidates_and_freezes_external_factor_artifact(client, monkeypatch) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    payload["shared"]["external_factor_artifacts"] = [{
        "manifest_path": "/research/gtht_handoff.json",
        "artifact_id": "academic_mom:abc",
        "manifest_sha256": "manifest-hash",
        "factor_sha256": "factor-hash",
    }]
    _update(client, workspace, payload)
    frozen_artifact = {
        "artifact_id": "academic_mom:abc",
        "kind": "precomputed_factor_artifact",
        "alpha_id": "academic_mom",
        "manifest_path": "/research/gtht_handoff.json",
        "manifest_sha256": "manifest-hash",
        "factor_path": "/research/factor.parquet",
        "factor_sha256": "factor-hash",
        "information_time": "daily_bar_close",
        "execution": "next_bar",
        "research_status": "experimental_unvalidated",
        "rows": 3980,
        "products": 97,
        "finite_observations": 194316,
    }
    monkeypatch.setattr(
        "server.services.external_factor_artifacts.validate_and_freeze",
        lambda path: frozen_artifact,
    )

    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    })

    assert response.status_code == 202, response.get_data(as_text=True)
    run = response.get_json()["run"]
    assert (
        run["run_spec"]["configuration"]["shared"]["external_factor_artifacts"]
        == [frozen_artifact]
    )
    job = JobRepository().list(owner="alice", run_id=run["run_id"])[0]
    assert job.job_spec["external_factor_artifacts"] == [frozen_artifact]
    from server.jobs.planning.research_execution import _artifact_plan_rows

    assert _artifact_plan_rows(job.job_spec) == [{
        "artifact_id": "academic_mom:abc",
        "manifest_sha256": "manifest-hash",
        "factor_sha256": "factor-hash",
    }]


def test_run_rejects_external_factor_when_hash_changes(client, monkeypatch) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    payload["shared"]["external_factor_artifacts"] = [{
        "manifest_path": "/research/gtht_handoff.json",
        "factor_sha256": "old-hash",
    }]
    _update(client, workspace, payload)
    monkeypatch.setattr(
        "server.services.external_factor_artifacts.validate_and_freeze",
        lambda path: {
            "artifact_id": "academic_mom:new",
            "manifest_sha256": "manifest-hash",
            "factor_sha256": "new-hash",
        },
    )

    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    })

    assert response.status_code == 400
    assert "factor_sha256 changed" in response.get_json()["error"]


def test_historical_run_can_be_cloned_into_a_new_editable_workspace(client, tmp_path) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    submitted = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
    }).get_json()
    _update(client, workspace, _payload(workspace, n="20d"))

    with manager_research_request(tmp_path, owner="alice") as request:
        cloned = request(
            "POST", f"/api/runs/{submitted['run_id']}/clone-workspace",
            json={"title": "Historical IC clone"},
        )

    assert cloned.status_code == 201, cloned.text
    value = cloned.json()["workspace"]
    assert value["workspace_id"] != workspace["workspace_id"]
    assert value["title"] == "Historical IC clone"
    assert value["configuration"]["revision"] == 1
    assert value["configuration"]["payload"]["analyses"]["ic"]["factor_configs"] == [{"N": "10d"}]


def test_migration_repairs_registered_settings_in_already_migrated_templates(client) -> None:
    workspace = _create_workspace(client)
    template = research_configurations.save_template(
        workspace_id=workspace["workspace_id"], owner="alice", name="pre-fix migration",
    )
    payload = template["payload"]
    payload["analyses"]["backtest"] = {
        "factor": "MmRet|P:CA|N:10d|$F:1d",
        "local_settings": {"start_date": "2024-01-01"},
        "groups": [],
    }
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        conn.execute(
            """
            UPDATE research_configurations
            SET payload_json=?, legacy_template_id='MmRet:legacy-before-fix'
            WHERE configuration_id=?
            """,
            (json.dumps(payload), template["configuration_id"]),
        )

    dry_run = configuration_migration.migrate_legacy_templates(apply=False)
    applied = configuration_migration.migrate_legacy_templates(apply=True)
    repaired = research_configurations.list_templates(owner="alice")[0]

    assert dry_run["canonical_templates_repaired"] == 1
    assert applied["canonical_templates_repaired"] == 1
    backtest = repaired["payload"]["analyses"]["backtest"]
    assert backtest["factor"] == "MmRet|P:CA|N:10d|$F:1d"
    assert backtest["execution"]["settings"] == {"start_date": "2024-01-01"}
    assert "local_settings" not in backtest


def test_configuration_schema_migration_replaces_legacy_settings_atomically(client) -> None:
    workspace = _create_workspace(client)
    legacy = workspace["configuration"]["payload"]
    legacy["schema_version"] = 2
    legacy["analyses"]["backtest"] = {
        "local_settings": {"start_date": "2024-01-01"},
        "groups": [],
    }
    with connect_sqlite(Settings.CACHE_DB_PATH) as conn:
        conn.execute(
            "UPDATE research_configurations SET schema_version=2, payload_json=? "
            "WHERE configuration_id=?",
            (json.dumps(legacy), workspace["configuration"]["configuration_id"]),
        )

    report = configuration_migration.migrate_legacy_workspaces_and_runs(apply=True)
    migrated = research_configurations.load_workspace_configuration(
        workspace_id=workspace["workspace_id"], owner="alice",
    )

    assert report["configuration_schema_upgrades"] == 1
    assert migrated["schema_version"] == 3
    backtest = migrated["payload"]["analyses"]["backtest"]
    assert backtest["execution"]["settings"] == {"start_date": "2024-01-01"}
    assert "local_settings" not in backtest


def test_non_backtest_analyses_dispatch_importable_process_runners(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic", "factor_evaluation", "factor_type_analysis"],
    })

    assert response.status_code == 202, response.get_data(as_text=True)
    jobs = JobRepository().list(owner="alice", run_id=response.get_json()["run_id"], limit=20)
    assert {job.kind for job in jobs} == {
        "ic", "factor_evaluation", "factor_type_analysis",
    }
    assert {job.kind: job.runner_path for job in jobs} == {
        "ic": "server.jobs.dispatch.research_runners:run_ic",
        "factor_evaluation": "server.jobs.dispatch.research_runners:run_factor_evaluation",
        "factor_type_analysis": "server.jobs.dispatch.research_runners:run_factor_type_analysis",
    }
    assert all(job.summary()["execution_mode"] == "process" for job in jobs)
    assert all("page_uuid" not in job.job_spec and "view_uuid" not in job.job_spec for job in jobs)
    assert all(
        job.run_spec_hash == response.get_json()["run"]["run_spec_hash"]
        for job in jobs
    )


def test_submission_snapshots_server_side_scheduling_entitlement(client, monkeypatch) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    monkeypatch.setattr(
        "server.modules.research.research_jobs.entitlement_for_owner",
        lambda owner: SchedulingEntitlement(
            priority_class="high", weight=2.0,
            reserved_capacity_class="research-admin", max_concurrency=2,
        ),
    )

    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
        "entitlement": {"priority_class": "admin", "weight": 999},
    })

    assert response.status_code == 202
    job = JobRepository().list(owner="alice", run_id=response.get_json()["run_id"])[0]
    assert job.entitlement.priority_class == "high"
    assert job.entitlement.weight == 2.0
    assert job.entitlement.max_concurrency == 2


def test_submission_payload_cannot_write_terminal_assurance(client) -> None:
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))

    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["ic"],
        "terminal_assurance": {
            "disposition": "trusted",
            "policy_hash": "forged",
        },
    })

    assert response.status_code == 202
    job = JobRepository().list(
        owner="alice",
        run_id=response.get_json()["run_id"],
    )[0]
    assert job.terminal_assurance is None
    assert job.summary()["has_terminal_assurance"] is False
    assert "terminal_assurance" not in job.summary()


def test_legacy_backtest_rejected_before_source_revision_snapshot(
    client,
    monkeypatch,
) -> None:
    monkeypatch.setenv("GTHT_SOURCE_REVISION", "old-backend-revision")
    workspace = _create_workspace(client)
    _update(client, workspace, _payload(workspace))
    response = client.post(
        "/api/runs",
        json={
            "workspace_id": workspace["workspace_id"],
            "configuration_revision": workspace["configuration"]["revision"],
            "analyses": ["backtest"],
        },
        base_url="http://localhost:8141",
    )
    assert response.status_code == 400
    assert response.get_json()["code"] == "legacy_backtest_unavailable"
    assert JobRepository().list(owner="alice") == []


def test_retired_backtest_freezes_owner_product_group_before_rejecting_submit(client, monkeypatch) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    backtest = payload["analyses"]["backtest"]
    backtest["product_selections"] = {}
    backtest["groups"][0]["product_path_selection"] = {
        "product_path_selection_id": "owner-group",
    }
    _update(client, workspace, payload)
    monkeypatch.setattr(
        "server.modules.products.product_group_store.load_product_groups",
        lambda owner: [{"id": "owner-group", "name": "Owner group", "paths": ["core8_path"]}],
    )
    request_payload = {
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
    }
    prepared = research_jobs._prepare_local_research_run_request(
        request_payload, owner="alice",
    )
    frozen = prepared["run_spec"]["configuration"]["shared"][
        "product_selections"
    ]["owner-group"]
    assert frozen["paths"] == ["core8_path"]
    assert "selected_paths" not in frozen
    assert frozen["product_group_template_id"] == "owner-group"
    response = client.post("/api/runs", json=request_payload)

    assert response.status_code == 400
    assert response.get_json()["code"] == "legacy_backtest_unavailable"
    assert JobRepository().list(owner="alice") == []


def test_run_rejects_unresolvable_product_selection_before_creating_job(client, monkeypatch) -> None:
    workspace = _create_workspace(client)
    payload = _payload(workspace)
    backtest = payload["analyses"]["backtest"]
    backtest["product_selections"] = {}
    backtest["groups"][0]["product_path_selection"] = {
        "product_path_selection_id": "missing-group",
    }
    _update(client, workspace, payload)
    monkeypatch.setattr(
        "server.modules.products.product_group_store.load_product_groups", lambda owner: [],
    )

    response = client.post("/api/runs", json={
        "workspace_id": workspace["workspace_id"],
        "configuration_revision": workspace["configuration"]["revision"],
        "analyses": ["backtest"],
    })

    assert response.status_code == 400
    assert "missing-group" in response.get_json()["error"]
    assert JobRepository().list(owner="alice", workspace_id=workspace["workspace_id"]) == []


def test_historical_v4_backtest_job_is_readable_but_cannot_retry(
    client,
) -> None:
    from tests.server.test_server_admission import ISSUER

    repository = JobRepository()
    historic_spec = {"run_spec": {
        "run_spec_version": 4,
        "analyses": ["backtest"],
        "configuration": {"analyses": {"backtest": {"execution": {
            "settings": {},
        }}}},
    }}
    succeeded = repository.create(JobRecord(
        job_id="historic-v4-succeeded", run_id="historic-run",
        owner="alice", workspace_id="historic-workspace", kind="backtest",
        owner_issuer=ISSUER, owner_subject="subject",
        status=JobStatus.SUBMITTED, job_spec=historic_spec,
        runner_path="historical.runner:run",
    ))
    repository.transition(succeeded.job_id, "planning", expected="submitted")
    repository.transition(succeeded.job_id, "queued", expected="planning")
    repository.transition(succeeded.job_id, "running", expected="queued")
    legacy_result = {"net_return": 0.125, "trade_count": 7, "format": "v4"}
    repository.transition(
        succeeded.job_id, "succeeded", expected="running",
        result_summary=legacy_result,
    )
    result = client.get(f"/api/jobs/{succeeded.job_id}/result")
    assert result.status_code == 200
    assert result.get_json()["success"] is True
    assert result.get_json()["result"] == legacy_result

    failed = repository.create(JobRecord(
        job_id="historic-v4-failed", run_id="historic-run",
        owner="alice", workspace_id="historic-workspace", kind="backtest",
        owner_issuer=ISSUER, owner_subject="subject",
        status=JobStatus.SUBMITTED, job_spec=historic_spec,
        runner_path="historical.runner:run",
    ))
    repository.transition(failed.job_id, "failed", expected="submitted")
    detail = client.get(f"/api/jobs/{failed.job_id}")
    assert detail.status_code == 200
    assert detail.get_json()["job_spec"]["run_spec"][
        "run_spec_version"
    ] == 4
    retry = client.post(f"/api/jobs/{failed.job_id}/retry")
    assert retry.status_code == 409
    assert retry.get_json()["code"] == "legacy_backtest_retry_unavailable"
    assert {job.job_id for job in repository.list(owner="alice")} == {
        succeeded.job_id, failed.job_id,
    }

    awaiting = repository.create(JobRecord(
        job_id="historic-v4-awaiting", run_id="historic-run",
        owner="alice", workspace_id="historic-workspace", kind="backtest",
        owner_issuer=ISSUER, owner_subject="subject",
        status=JobStatus.SUBMITTED, job_spec=historic_spec,
        runner_path="historical.runner:run",
    ))
    repository.transition(awaiting.job_id, "planning", expected="submitted")
    repository.set_execution_plan(
        awaiting.job_id, plan={}, notices=[], requires_confirmation=True,
    )
    approval = client.post(f"/api/jobs/{awaiting.job_id}/approve")
    assert approval.status_code == 409
    assert approval.get_json()["code"] == "legacy_backtest_approve_unavailable"
    assert repository.require(awaiting.job_id, owner="alice").status is JobStatus.AWAITING_CONFIRMATION


def test_view_lifecycle_is_not_a_research_job_api(client) -> None:
    workspace = _create_workspace(client)
    response = client.post("/api/view-leases", json={
        "view_uuid": "view-a", "workspace_id": workspace["workspace_id"],
    })
    assert response.status_code == 404


@pytest.mark.parametrize(("plan_kind", "can_retry"), (
    ("nautilus_strategy_family", True),
    ("nautilus_catalog_replay", False),
    ("backtest", False),
))
def test_nautilus_backtest_retry_copies_only_the_canonical_plan(client, plan_kind, can_retry):
    from server.services.nautilus_bridge.job_executor import NAUTILUS_BACKTEST_RUNNER_PATH
    from server.services.research_run_identity import NAUTILUS_RUN_SPEC_VERSION
    from tests.server.test_server_admission import ISSUER

    repository = JobRepository()
    job = repository.create(JobRecord(
        job_id="nautilus-retry-source", run_id="run-nautilus",
        owner="alice", workspace_id="workspace-nautilus", kind="backtest",
        owner_issuer=ISSUER, owner_subject="subject",
        status=JobStatus.SUBMITTED, job_spec={"run_spec": {
            "run_spec_version": NAUTILUS_RUN_SPEC_VERSION,
            "configuration": {"analyses": {"backtest": {"execution": {
                "backend": "nautilus_trader",
            }}}},
        }},
        runner_path=NAUTILUS_BACKTEST_RUNNER_PATH,
    ))
    repository.transition(job.job_id, "planning", expected="submitted")
    repository.set_execution_plan(
        job.job_id, plan={"kind": plan_kind, "jobs": []},
        notices=[], requires_confirmation=False,
    )
    repository.transition(job.job_id, "running", expected="queued")
    repository.transition(job.job_id, "failed", expected="running")
    response = client.post(f"/api/jobs/{job.job_id}/retry")
    if not can_retry:
        assert response.status_code == 409
        assert response.get_json()["code"] == "legacy_backtest_retry_unavailable"
        assert client.get(f"/api/jobs/{job.job_id}").status_code == 200
        return
    assert response.status_code == 202, response.get_data(as_text=True)
    retried = repository.require(response.get_json()["job_id"], owner="alice")
    assert retried.retry_of == job.job_id
    assert retried.execution_plan == {"kind": plan_kind, "jobs": []}
    assert retried.runner_path == NAUTILUS_BACKTEST_RUNNER_PATH


def test_nautilus_retry_after_cancellation_waits_for_approval_and_dispatches(
    client, tmp_path, monkeypatch,
):
    from server.jobs.dispatch import DispatchOutbox
    from server.jobs.dispatch.worker import DispatchWorker
    from server.services.nautilus_bridge.job_executor import (
        NAUTILUS_BACKTEST_RUNNER_PATH,
        NautilusJobExecutor,
    )
    from server.services.research_run_identity import hash_run_spec
    from tests.nautilus_strategy_job_fixture import strategy_job_inputs
    from tests.server.test_server_admission import ISSUER

    job_spec, plan, catalogs = strategy_job_inputs(tmp_path, monkeypatch)
    run_spec = job_spec["run_spec"]
    strategy = {
        "strategy_id": "threshold-treasury", "strategy_kind": "threshold",
        "requirements": {"factor_bindings": {
            "signal": run_spec["configuration"]["shared"]["factors"][0]["ref"],
        }},
    }
    run_spec["strategy_plan"] = [strategy]
    repository = JobRepository()
    outbox = DispatchOutbox(repository.db_path)
    old = repository.create(JobRecord(
        job_id="nautilus-awaiting-retry", run_id="run-nautilus",
        owner="alice", workspace_id="workspace-nautilus", kind="backtest",
        owner_issuer=ISSUER, owner_subject="subject", service_port=8001,
        status=JobStatus.SUBMITTED, job_spec={"owner": "alice", **job_spec},
        run_spec_hash=hash_run_spec(run_spec), runner_path=NAUTILUS_BACKTEST_RUNNER_PATH,
    ))
    repository.transition(old.job_id, JobStatus.PLANNING)
    repository.set_execution_plan(
        old.job_id, plan=plan, notices=[{"severity": "confirmation_required"}],
        requires_confirmation=True,
    )
    server_url = "http://localhost:8001"
    response = client.post(f"/api/jobs/{old.job_id}/cancel", base_url=server_url)
    assert response.get_json()["status"] == "cancelled"

    response = client.post(f"/api/jobs/{old.job_id}/retry", base_url=server_url)
    assert response.status_code == 202
    retried = repository.require(response.get_json()["job_id"], owner="alice")
    assert retried.status is JobStatus.AWAITING_CONFIRMATION
    assert retried.execution_plan == plan
    assert "strategy_specs" not in retried.job_spec
    from server.jobs.input_artifacts import canonical_strategy_spec_content, strategy_spec_artifact_name

    artifact_name = strategy_spec_artifact_name(canonical_strategy_spec_content(strategy))
    assert repository.load_artifact(
        job_id=retried.job_id, name=artifact_name, owner=retried.owner,
    )["artifact_role"] == "input"
    identity = (retried.job_id, retried.attempt)
    assert outbox.get(identity) is None

    approval_url = f"/api/jobs/{retried.job_id}/approve"
    client.set_cookie("tr-test-principal", "bob")
    assert client.post(approval_url, base_url=server_url).status_code == 404
    client.delete_cookie("tr-test-principal")
    approved = client.post(approval_url, base_url=server_url)
    assert approved.status_code == 200
    assert approved.get_json()["status"] == "queued"
    assert client.post(approval_url, base_url=server_url).status_code == 409
    message = outbox.get(identity).message

    from server.services.nautilus_bridge import catalog_plan

    def unexpected_replan(_run_spec):
        pytest.fail("retry must reuse the frozen catalog staging requests")

    monkeypatch.setattr(catalog_plan, "catalog_staging_requests", unexpected_replan)
    result = DispatchWorker(repository).execute(message, NautilusJobExecutor())
    assert result["status"] == "succeeded"
    completed = repository.require(retried.job_id, owner="alice")
    assert completed.result_summary["bars"] == 16
    assert completed.approved_at is not None
    digest = completed.result_summary["market_inputs_sha256"]
    assert len(digest) == 64

    receipt_path = catalogs.refs[0].catalog_dir / "factor_tester_catalog_receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["source_path"] = "/unstaged/provider/location"
    receipt["elapsed_ms"] += 25
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    unchanged = client.post(f"/api/jobs/{completed.job_id}/retry", base_url=server_url)
    assert unchanged.status_code == 202
    unchanged_job = repository.require(unchanged.get_json()["job_id"], owner="alice")
    assert unchanged_job.status is JobStatus.QUEUED
    assert unchanged_job.job_spec["_expected_native_market_inputs_sha256"] == digest
    message = outbox.get((unchanged_job.job_id, unchanged_job.attempt)).message
    assert DispatchWorker(repository).execute(message, NautilusJobExecutor())["status"] == "succeeded"

    # A linked attempt must fail before writing reports if the provider's
    # receipt declares a different source revision.
    receipt["source_sha256"] = "a" * 64
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    changed = client.post(f"/api/jobs/{unchanged_job.job_id}/retry", base_url=server_url)
    assert changed.status_code == 202
    changed_job = repository.require(changed.get_json()["job_id"], owner="alice")
    assert changed_job.job_spec["_expected_native_market_inputs_sha256"] == digest
    assert changed_job.status is JobStatus.AWAITING_CONFIRMATION
    assert client.post(
        f"/api/jobs/{changed_job.job_id}/approve", base_url=server_url,
    ).status_code == 200
    message = outbox.get((changed_job.job_id, changed_job.attempt)).message
    assert DispatchWorker(repository).execute(message, NautilusJobExecutor())["status"] == "failed"
    failed = repository.require(changed_job.job_id, owner="alice")
    assert "native market inputs differ" in failed.error["message"]
    assert all(
        item["artifact_role"] == "input"
        for item in repository.list_artifacts(job_id=failed.job_id, owner=failed.owner)
    )
    response = client.post(f"/api/jobs/{failed.job_id}/retry", base_url=server_url)
    assert response.status_code == 202
    pending = repository.require(response.get_json()["job_id"], owner="alice")
    assert pending.job_spec["_expected_native_market_inputs_sha256"] == digest



def test_ic_retry_keeps_previous_roll_input_hashes(client):
    from tests.server.test_server_admission import ISSUER
    from server.jobs.dispatch.contract import RESEARCH_PROCESS_RUNNER_PATHS
    from server.jobs.models import JobRecord
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.states import JobStatus

    repository = JobRepository()
    hashes = ["a" * 64]
    original = repository.create(JobRecord(
        job_id="ic-retry-roll-inputs", run_id="ic-retry-roll-inputs", kind="ic",
        owner="alice", workspace_id="ic-roll-inputs",
        owner_issuer=ISSUER, owner_subject="subject",
        status=JobStatus.SUBMITTED, job_spec={"run_spec": {"run_spec_version": 4}},
        runner_path=RESEARCH_PROCESS_RUNNER_PATHS["ic"],
    ))
    repository.transition(original.job_id, "planning", expected="submitted")
    repository.set_execution_plan(
        original.job_id, plan={"kind": "ic", "jobs": []},
        notices=[], requires_confirmation=False,
    )
    repository.transition(original.job_id, "running", expected="queued")
    repository.transition(
        original.job_id, "succeeded", expected="running",
        result_summary={"continuous_adjustment_input_hashes": hashes},
    )

    response = client.post(f"/api/jobs/{original.job_id}/retry")

    assert response.status_code == 202, response.get_data(as_text=True)
    retried = repository.require(response.get_json()["job_id"], owner="alice")
    assert retried.job_spec["_expected_ic_adjustment_input_hashes"] == hashes
    assert retried.run_spec_hash == original.run_spec_hash


def test_nautilus_retry_cannot_be_claimed_for_replanning_and_failed_plan_is_terminal(
    client, monkeypatch, tmp_path,
):
    from server.jobs.dispatch import DispatchOutbox
    from server.modules.research.job_api import write_routes
    from server.services.nautilus_bridge.job_executor import NAUTILUS_BACKTEST_RUNNER_PATH
    from server.services.research_run_identity import NAUTILUS_RUN_SPEC_VERSION
    from tests.server.test_server_admission import ISSUER

    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    repository = JobRepository()
    old = repository.create(JobRecord(
        job_id="nautilus-retry-plan-failure", run_id="run-nautilus",
        owner="alice", owner_issuer=ISSUER, owner_subject="subject",
        workspace_id="workspace-nautilus", kind="backtest",
        status=JobStatus.PLANNING, runner_path=NAUTILUS_BACKTEST_RUNNER_PATH,
        job_spec={"run_spec": {"run_spec_version": NAUTILUS_RUN_SPEC_VERSION}},
    ))
    repository.set_execution_plan(
        old.job_id, plan={"kind": "nautilus_strategy_family"},
        notices=[], requires_confirmation=False,
    )
    repository.transition(old.job_id, JobStatus.RUNNING, expected=JobStatus.QUEUED)
    repository.transition(old.job_id, JobStatus.FAILED, expected=JobStatus.RUNNING)

    observed = []

    retain = write_routes.retain_product_scope

    def observe_before_retaining(repo, *, job_id, **kwargs):
        retry = repo.require(job_id)
        observed.append(retry)
        assert retry.status is JobStatus.PLANNING
        assert repo.claim_planning(job_id, retry.attempt) is None
        return retain(repo, job_id=job_id, **kwargs)

    def fail_plan(_repo, _job_id, **_kwargs):
        raise RuntimeError("injected native retry plan storage failure")

    monkeypatch.setattr(write_routes, "retain_product_scope", observe_before_retaining)
    monkeypatch.setattr(JobRepository, "set_execution_plan", fail_plan)
    response = client.post(f"/api/jobs/{old.job_id}/retry")
    assert response.status_code == 500
    attempt, = observed
    failed = repository.require(attempt.job_id)
    assert failed.retry_of == old.job_id
    assert failed.status is JobStatus.FAILED
    assert failed.error["message"] == "injected native retry plan storage failure"
    assert DispatchOutbox(repository.db_path).get((failed.job_id, failed.attempt)) is None


@pytest.mark.parametrize(("kind", "version", "selection", "retained", "expected"), [
    ("backtest", 10, ["ic_series", "backtest_fills"], ["equity_curve"], ["backtest_fills"]),
    ("backtest", 10, [], ["equity_curve"], []),
    ("backtest", 10, None, ["equity_curve"], []),
    ("backtest", 4, [], ["equity_curve"], ["equity_curve"]),
    ("ic", 10, ["ic_series", "backtest_fills"], ["ic_statistics"], ["ic_series"]),
    ("ic", 10, [], ["ic_statistics"], []),
    ("ic", 10, None, ["ic_statistics"], ["ic_statistics"]),
    ("factor_evaluation", 8, ["factor_series"], ["factor_series_values"], ["factor_series"]),
])
def test_job_results_declare_only_the_frozen_outputs_for_its_analysis(
    client, kind, version, selection, retained, expected,
):
    from tests.server.test_server_admission import ISSUER

    repository = JobRepository()
    run_spec = {"run_spec_version": version}
    if selection is not None:
        run_spec["output_requests"] = selection
    job = repository.create(JobRecord(
        job_id="frozen-output-selection", run_id="run-outputs",
        owner="alice", owner_issuer=ISSUER, owner_subject="subject",
        workspace_id="workspace-outputs", kind=kind, status=JobStatus.SUBMITTED,
        job_spec={"output_requests": retained, "run_spec": run_spec},
    ))
    response = client.get(f"/api/jobs/{job.job_id}")
    assert response.status_code == 200, response.get_data(as_text=True)
    detail = response.get_json()
    assert job.summary()["output_requests"] == detail["output_requests"] == expected
    assert [item["name"] for item in detail["output_declarations"]] == expected



def test_job_inputs_do_not_create_output_declarations(client):
    from tests.server.test_server_admission import ISSUER

    repository = JobRepository()
    job = repository.create(JobRecord(
        job_id="input-output-names", run_id="run-outputs",
        owner="alice", owner_issuer=ISSUER, owner_subject="subject",
        workspace_id="workspace-outputs", kind="ic", status=JobStatus.SUBMITTED,
        job_spec={"run_spec": {"output_requests": []}},
    ))
    repository.record_artifact(
        job_id=job.job_id, name="ic_statistics_data", artifact_role="input",
        relative_path="input.json", content_type="application/json",
        content_hash="a" * 64, size_bytes=8,
    )
    repository.record_artifact(
        job_id=job.job_id, name="ic_series_data", artifact_role="output",
        relative_path="output.json", content_type="application/json",
        content_hash="b" * 64, size_bytes=8,
    )
    response = client.get(f"/api/jobs/{job.job_id}")
    assert response.status_code == 200, response.get_data(as_text=True)
    assert [item["name"] for item in response.get_json()["output_declarations"]] == ["ic_series"]
