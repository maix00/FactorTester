from __future__ import annotations

from server.jobs.planning.research_execution import _strategy_execution_block
from server.services.factor_strategy_templates import (
    factor_strategy_catalog,
    normalize_factor_strategy_binding,
)
from server.services.nautilus_bridge.strategy_families import (
    CrossSectionalGroup,
    ThresholdState,
)
from tools.strategies.parameter_contract import (
    registered_default_value,
    registered_option_values,
)


def test_quantity_rounding_is_a_strategy_parameter_for_current_templates() -> None:
    catalog = factor_strategy_catalog()
    strategies = {item["kind"]: item for item in catalog["items"]}

    assert strategies["cross_sectional_group"]["revision_ref"].endswith(":4")
    assert strategies["threshold"]["revision_ref"].endswith(":3")
    for strategy in strategies.values():
        field = next(
            item for item in strategy["configuration_schema"]["fields"]
            if item["key"] == "quantity_rounding_policy"
        )
        assert field["values"] == ["floor_to_lot", "nearest_lot"]
        assert field["default"] == "floor_to_lot"


def test_historical_template_keeps_its_frozen_parameters_and_runtime_default() -> None:
    signal = f"factor:v2:{'A' * 43}"
    binding = normalize_factor_strategy_binding({
        "template_ref": "nautilus-factor-strategy:cross-sectional-group",
        "revision_ref": "nautilus-factor-strategy-revision:cross-sectional-group:3",
        "strategy_id": "group-v3",
        "binding_id": "binding-v3",
        "factor_bindings": {"signal": signal},
        "parameters": {"split_count": 4, "group_index": 2},
        "product_group_ref": "products:rates",
    })

    assert "quantity_rounding_policy" not in binding["parameters"]
    strategy = _strategy_execution_block(
        {"strategy_specs": [binding]}, {"factors": [{"ref": signal, "alias": "signal"}]},
    )
    assert strategy["parameters"]["quantity_rounding_policy"] == "floor_to_lot"


def test_strategy_rounding_policy_survives_freeze_and_family_validation() -> None:
    signal = f"factor:v2:{'A' * 43}"
    binding = normalize_factor_strategy_binding({
        "template_ref": "nautilus-factor-strategy:cross-sectional-group",
        "revision_ref": "nautilus-factor-strategy-revision:cross-sectional-group:4",
        "strategy_id": "group-v4",
        "binding_id": "binding-v4",
        "factor_bindings": {"signal": signal},
        "parameters": {
            "split_count": 4,
            "group_index": 2,
            "quantity_rounding_policy": "nearest_lot",
        },
        "product_group_ref": "products:rates",
    })
    strategy = _strategy_execution_block(
        {"strategy_specs": [binding]}, {"factors": [{"ref": signal, "alias": "signal"}]},
    )
    assert strategy["parameters"]["quantity_rounding_policy"] == "nearest_lot"
    assert CrossSectionalGroup(4, 2, quantity_rounding_policy="nearest_lot").quantity_rounding_policy == "nearest_lot"
    assert ThresholdState(1, 0, quantity_rounding_policy="nearest_lot").quantity_rounding_policy == "nearest_lot"


def test_rounding_policy_default_and_allowed_values_are_owned_by_strategy_domain() -> None:
    assert registered_default_value("quantity_rounding_policy") == "floor_to_lot"
    assert registered_option_values("quantity_rounding_policy") == frozenset({
        "floor_to_lot", "nearest_lot",
    })


def test_threshold_v3_freezes_absolute_or_quantile_mode_and_factor_roles() -> None:
    signal = f"factor:v2:{'A' * 43}"
    entry = f"factor:v2:{'B' * 43}"
    exit_ = f"factor:v2:{'C' * 43}"
    raw = {
        "template_ref": "nautilus-factor-strategy:threshold",
        "revision_ref": "nautilus-factor-strategy-revision:threshold:3",
        "strategy_id": "threshold-quantile",
        "binding_id": "threshold-quantile-binding",
        "factor_bindings": {"signal": signal, "entry": entry, "exit": exit_},
        "parameters": {
            "threshold_mode": "cross_section_quantile",
            "quantile_entry": 0.8,
            "quantile_exit": 0.6,
        },
        "product_group_ref": "products:rates",
    }

    binding = normalize_factor_strategy_binding(raw)
    assert binding["parameters"]["threshold_mode"] == "cross_section_quantile"
    assert binding["parameters"]["quantile_entry"] == 0.8
    assert binding["parameters"]["quantile_exit"] == 0.6
    assert set(binding["factor_bindings"]) == {"signal", "entry", "exit"}


def test_historical_threshold_v2_remains_absolute_only() -> None:
    signal = f"factor:v2:{'A' * 43}"
    binding = normalize_factor_strategy_binding({
        "template_ref": "nautilus-factor-strategy:threshold",
        "revision_ref": "nautilus-factor-strategy-revision:threshold:2",
        "strategy_id": "threshold-v2",
        "binding_id": "threshold-v2-binding",
        "factor_bindings": {"signal": signal},
        "parameters": {"entry_threshold": 1, "exit_threshold": 0},
        "product_group_ref": "products:rates",
    })

    assert binding["parameters"] == {
        "entry_threshold": 1.0,
        "exit_threshold": 0.0,
        "side_mode": "long_short",
        "quantity_rounding_policy": "floor_to_lot",
    }
