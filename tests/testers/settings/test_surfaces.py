"""Tests for the backend-declared settings surfaces + flows (the manifest-driven
list/panel infrastructure consumed by the neutral frontend common components)."""

from __future__ import annotations

from tests.testers.settings.application_registry import setting_application


def _surfaces(app: str) -> dict[str, dict]:
    return {s["key"]: s for s in setting_application(app).manifest()["surfaces"]}


def _flows(app: str) -> dict[str, dict]:
    return {f["key"]: f for f in setting_application(app).manifest()["flows"]}


def test_ic_declares_single_select_select_then_run_list() -> None:
    surfaces = _surfaces("ic_test")
    ic = surfaces["ic_configs"]
    assert ic["kind"] == "list"
    assert ic["selection"] == "single"
    assert ic["run_mode"] == "select_then_run"
    assert ic["editable"] is True
    assert ic["label"] == "配置组设置"
    assert ic["item_label"] == "配置组"
    assert ic["content_adapter"] == "ic_configuration_groups"


def test_ic_flows_declared() -> None:
    flows = _flows("ic_test")
    assert set(flows) == {"add_config", "edit", "delete"}
    assert flows["add_config"]["kind"] == "create"
    assert flows["add_config"]["label"] == "新增配置组"
    assert (flows["edit"]["min_selected"], flows["edit"]["max_selected"]) == (1, 1)


def test_flows_only_reference_declared_list_surfaces() -> None:
    for app in ("ic_test", "factor_evaluation"):
        manifest = setting_application(app).manifest()
        list_surface_keys = {s["key"] for s in manifest["surfaces"] if s["kind"] == "list"}
        for flow in manifest["flows"]:
            assert flow["surface"] in list_surface_keys, (
                f"{app}: flow {flow['key']} references non-list surface {flow['surface']}"
            )
