"""Nautilus configuration previews must be authenticated and fail closed."""

from __future__ import annotations

from types import SimpleNamespace

from flask import Flask

from server.modules.nautilus_workbench import nautilus_workbench_bp
from server.modules.single_factor_test.research_jobs import (
    _RunRequestError,
    _reject_unavailable_nautilus_run,
)
from server.services.research_run_identity import (
    NAUTILUS_RUN_SPEC_VERSION,
    RUN_SPEC_VERSION,
    run_spec_version_for_configuration,
)
from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
from server.services.nautilus_bridge.version import NAUTILUS_BACKTEST_CONTRACT_VERSION


def _client():
    app = Flask(__name__)
    app.secret_key = "test-only"
    app.register_blueprint(nautilus_workbench_bp)
    return app.test_client()


def test_preview_requires_login_and_reflects_runner_readiness(monkeypatch):
    import server.modules.nautilus_workbench as workbench

    monkeypatch.setattr(workbench, "nautilus_backtest_submission_capability", lambda: {
        "available": False, "reason": "test runner is not ready",
    })
    client = _client()
    body = {
        "analysis_kind": "backtest",
        "configuration": {"analyses": {"backtest": {"execution": {
            "backend": "nautilus_trader", "contract_version": NAUTILUS_BACKTEST_CONTRACT_VERSION, "settings": {
            "data_source_ref": "T/MIN1",
            "product_scope_refs": ["product-group:treasuries"],
            "instrument_execution_policy": freeze_instrument_execution_policy(
                preset="basic",
            ).manifest(),
            "start_utc": "2025-04-01T01:00:00Z",
            "end_utc": "2025-05-01T07:15:00Z",
            "bar_end_timestamps": True,
            "execution_price_basis": "open",
            "execution_timing": "next_bar_open",
            "fee_mode": "zero",
        }}}}},
    }
    assert client.post("/api/nautilus/config/preview", json=body).status_code == 401
    monkeypatch.setattr(workbench, "current_user", lambda: "tester")
    response = client.post("/api/nautilus/config/preview", json=body)
    assert response.status_code == 200
    assert response.json["ready"] is False
    assert response.json["engine"] == "nautilus_trader"
    assert any(
        item["path"] == "execution.engine"
        and item["reason"] == "test runner is not ready"
        for item in response.json["blockers"]
    )


def test_preview_does_not_add_unconditional_runner_blocker(monkeypatch):
    import server.modules.nautilus_workbench as workbench

    monkeypatch.setattr(workbench, "nautilus_backtest_submission_capability", lambda: {
        "available": True, "reason": "",
    })
    monkeypatch.setattr(
        workbench,
        "compile_frozen_execution_plan",
        lambda *args, **kwargs: SimpleNamespace(manifest=lambda: {"engine": "nautilus_trader"}),
    )
    monkeypatch.setattr(workbench, "current_user", lambda: "tester")
    client = _client()
    response = client.post("/api/nautilus/config/preview", json={
        "analysis_kind": "backtest",
        "configuration": {"analyses": {"backtest": {"execution": {
            "backend": "nautilus_trader", "contract_version": NAUTILUS_BACKTEST_CONTRACT_VERSION,
            "settings": {"data_source_ref": "T/MIN1"},
        }}}},
    })

    assert response.status_code == 200
    assert response.json["ready"] is True
    assert not any(item["path"] == "execution.engine" for item in response.json["blockers"])


def test_authoring_preview_uses_the_registered_backtest_outputs(monkeypatch):
    import server.modules.nautilus_workbench as workbench
    from server.modules.shared.run_spec_resolution import freezing

    monkeypatch.setattr(workbench, "current_user", lambda: "tester")
    monkeypatch.setattr(workbench, "nautilus_backtest_submission_capability", lambda: {
        "available": True, "reason": "",
    })
    calls = []

    def freeze(_configuration, *, report_requested):
        calls.append(report_requested)
        return {"payload": {"analyses": {"backtest": {"execution": {
            "nautilus_contract": {"settings": {}},
        }}}}}

    monkeypatch.setattr(freezing, "freeze_nautilus_execution_policy", freeze)
    monkeypatch.setattr(
        workbench, "compile_frozen_execution_plan",
        lambda *_args, **_kwargs: SimpleNamespace(manifest=dict),
    )
    body = {
        "analysis_kind": "backtest",
        "configuration": {"analyses": {"backtest": {"execution": {
            "backend": "nautilus_trader",
            "contract_version": NAUTILUS_BACKTEST_CONTRACT_VERSION,
            "settings": {"generate_backtest_report": True},
        }}}},
    }
    client = _client()
    for requested in (["backtest_fills"], ["backtest_report"]):
        response = client.post("/api/nautilus/config/preview", json={**body, "output_requests": requested})
        assert response.status_code == 200
        assert response.json["ready"] is True
    assert calls == [False, True]
    response = client.post("/api/nautilus/config/preview", json={**body, "output_requests": ["ic_statistics"]})
    assert response.status_code == 400
    assert calls == [False, True]


def test_frozen_nautilus_backend_is_admitted_only_when_runner_is_ready(monkeypatch):
    from server.services.nautilus_bridge import capabilities

    prepared = {"analyses": ["backtest"], "frozen_configuration": {"payload": {"analyses": {
        "backtest": {"execution": {
            "backend": "nautilus_trader", "contract_version": NAUTILUS_BACKTEST_CONTRACT_VERSION, "settings": {},
        }},
    }}}}
    monkeypatch.setattr(
        capabilities, "nautilus_backtest_submission_capability",
        lambda: {"available": False, "reason": "runner unavailable"},
    )
    try:
        _reject_unavailable_nautilus_run(prepared)
    except _RunRequestError as exc:
        assert exc.details["code"] == "nautilus_execution_unavailable"
        assert str(exc) == "runner unavailable"
    else:
        raise AssertionError("Nautilus Run was admitted without a ready runner")

    monkeypatch.setattr(
        capabilities, "nautilus_backtest_submission_capability",
        lambda: {"available": True, "reason": ""},
    )
    _reject_unavailable_nautilus_run(prepared)


def test_run_spec_version_follows_selected_backtest_backend():
    configuration = {"analyses": {"backtest": {"execution": {
        "backend": "nautilus_trader", "contract_version": NAUTILUS_BACKTEST_CONTRACT_VERSION,
        "settings": {},
    }}}}
    assert run_spec_version_for_configuration(
        configuration, ["backtest"],
    ) == NAUTILUS_RUN_SPEC_VERSION
    assert run_spec_version_for_configuration(
        configuration, ["ic"],
    ) == RUN_SPEC_VERSION


def test_legacy_backtest_cannot_fall_through_runner():
    prepared = {"analyses": ["backtest"], "frozen_configuration": {
        "payload": {"analyses": {"backtest": {"execution": {
            "settings": {},
        }}}},
    }}
    try:
        _reject_unavailable_nautilus_run(prepared)
    except _RunRequestError as exc:
        assert exc.details["code"] == "legacy_backtest_unavailable"
    else:
        raise AssertionError("Legacy backtest fell through to the retired runner")
