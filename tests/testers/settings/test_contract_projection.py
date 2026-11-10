from __future__ import annotations

import pytest

from tests.testers.settings.application_registry import (
    nautilus_configuration_application,
    setting_application,
)


_APPLICATIONS = (
    "group_test",
    "ic_test",
    "factor_evaluation",
    "factor_type_analysis",
)


@pytest.mark.parametrize("application_name", _APPLICATIONS)
def test_registered_setting_projections_have_exact_keys(application_name: str) -> None:
    """A client sees one closed field set in every projection."""
    application = setting_application(application_name)
    manifest = application.manifest()
    registered = set(application.settings)

    assert set(manifest["defaults"]) == registered
    assert set(manifest["field_contracts"]["settings"]) == registered
    assert all(manifest["defaults"][key]["module"] for key in registered)


@pytest.mark.parametrize("application_name", _APPLICATIONS)
def test_condition_dependencies_are_registered_before_reaching_clients(
    application_name: str,
) -> None:
    application = setting_application(application_name)

    for setting in application.settings.values():
        dependencies = set(setting.visible_if)
        dependencies.update(setting.editable_if)
        dependencies.update(setting.default_if)
        assert dependencies <= set(application.settings), (
            f"{application_name}/{setting.key} references unregistered "
            f"settings: {sorted(dependencies - set(application.settings))}"
        )


def test_backtest_configuration_exposes_run_spec_and_nautilus_fields_only() -> None:
    application = nautilus_configuration_application()
    manifest = application.manifest()

    assert application.application == "group_test"
    assert {
        "factor_mode", "warmup_mode", "warmup_window", "venues",
        "instrument_execution_policy", "execution_price_basis",
    } <= set(application.settings)
    assert application.settings["factor_mode"].default == "precomputed"
    assert application.settings["warmup_mode"].default == "auto"
    assert application.settings["venues"].serialization["kind"] == (
        "nautilus_venue_configs"
    )
    assert application.settings["execution_price_basis"].default == "open"
    assert not {
        "engine", "engine_mode", "fee_mode", "margin_mode",
        "liquidity_mode", "participation_rate", "strategy_intent_mode",
    }.intersection(application.settings)
    assert "configuration_item_contract" not in manifest
    assert "strategy_editor" not in manifest
