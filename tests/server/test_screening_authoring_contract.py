"""The normal test-authoring contract exposes registered non-Bar strategy types."""
from server.services.configuration_authoring.native_venues import backtest_editor_contract


def test_screening_has_registered_strategy_editor_without_bar_requirement():
    contract = backtest_editor_contract(locale="zh")
    assert "screening" in contract["schema"]["properties"]["analyses"]["properties"]
    options = contract["analysis_options"]["screening"]
    assert options["input_editor"] == "strategies"
    assert options["requires_products"] is False
    assert options["root_inputs"] is True
    assert "previous_job_id" in contract["input_schemas"]["screening"]["properties"]


def test_new_authoring_type_is_discovered_from_existing_registry(monkeypatch):
    from tools.testers.settings.applications import analysis_settings_registry
    from tools.testers.settings.registry import ApplicationSettings
    monkeypatch.setattr(analysis_settings_registry, "_applications", dict(analysis_settings_registry._applications))
    app = ApplicationSettings("isolated_registered_workflow")
    app.register_manifest_extension("authoring", {"kind": "isolated_workflow", "input_editor": "strategies", "requires_products": False})
    analysis_settings_registry.register(app)
    contract = backtest_editor_contract(locale="en")
    assert contract["analysis_options"]["isolated_workflow"]["input_editor"] == "strategies"
    assert "isolated_workflow" in contract["schema"]["properties"]["analyses"]["properties"]
