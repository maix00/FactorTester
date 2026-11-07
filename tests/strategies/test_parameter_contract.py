from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tools.strategies.parameter_contract import (
    registered_default_value,
    registered_option_values,
    required_strategy_value,
    strategy_value,
    validate_resolved_strategy_settings,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_policy_defaults_and_options_are_owned_by_strategy_domain() -> None:
    assert registered_default_value("allocation_policy") == "equal_notional"
    assert registered_option_values("position_policy") == frozenset({
        "rebalance_to_target", "buy_and_hold",
        "incremental_buy_and_hold_fixed_leverage",
    })
    assert registered_default_value("execution_delay_bars") == 1


def test_legacy_editor_field_definitions_share_strategy_domain_options() -> None:
    from tools.testers.backtest.modules.group.settings import group_policy_fields

    fields = group_policy_fields()
    assert fields["allocation_policy"].default == registered_default_value(
        "allocation_policy"
    )
    assert {value for value, _label in fields["allocation_policy"].options} == set(
        registered_option_values("allocation_policy")
    )


def test_strategy_values_keep_validating_resolved_runtime_configuration() -> None:
    settings = {
        "rebalance_trigger": "membership_change",
        "position_policy": "buy_and_hold",
        "allocation_policy": "equal_notional",
    }
    assert required_strategy_value(settings, "position_policy") == "buy_and_hold"
    assert strategy_value(settings, "allocation_policy") == "equal_notional"
    validate_resolved_strategy_settings(settings)


@pytest.mark.parametrize(
    "settings",
    [
        {"rebalance_trigger": "unknown", "position_policy": "buy_and_hold"},
        {"rebalance_trigger": "on_factor_signal"},
        {"rebalance_mode": "daily"},
    ],
)
def test_strategy_contract_rejects_invalid_or_legacy_values(settings) -> None:
    with pytest.raises(ValueError):
        validate_resolved_strategy_settings(settings)


def test_strategy_parameter_contract_does_not_import_legacy_settings_registry() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from tools.strategies.parameter_contract import registered_default_value; "
                "assert registered_default_value('allocation_policy') == 'equal_notional'; "
                "assert 'tools.testers.settings.applications' not in sys.modules; "
                "assert 'tools.testers.backtest.modules.registry' not in sys.modules"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr


def test_old_settings_owned_strategy_fields_path_is_removed() -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import importlib.util; "
                "assert importlib.util.find_spec("
                "'tools.testers.settings.strategy_fields') is None"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
