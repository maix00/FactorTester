"""Legacy settings are decoded without loading the retired execution modules."""

from __future__ import annotations

import sys


def test_group_snapshot_migration_uses_nautilus_defaults_and_preserves_old_values():
    from server.modules.templates.backend_settings_migration import (
        migrate_snapshot_backend_settings,
    )

    snapshot = {
        "local_settings": {
            "backendBacktestSettings": {
                "local_values": {
                    "engine_mode": "basic",
                    "factor_mode": "incremental",
                },
                "group_values": {
                    "g1": {"position_policy": "buy_and_hold"},
                },
            },
        },
        "group_settings": {
            "groups": [{
                "id": "g1",
                "name": "T portfolio",
                "splitCount": 2,
                "groupIndex": 1,
                "position_policy": "buy_and_hold",
                "obsolete_browser_label": "discard",
            }],
        },
    }

    migrated, changed = migrate_snapshot_backend_settings(snapshot)

    assert changed is True
    group = migrated["group_settings"]["groups"][0]
    assert group["position_policy"] == "buy_and_hold"
    assert "obsolete_browser_label" not in group
    assert migrated["execution"]["settings"]["factor_mode"] == "incremental"
    assert migrated["execution"]["settings"]["engine_mode"] == "basic"
    assert not any(
        module.startswith("tools.testers.backtest")
        for module in sys.modules
    )


def test_research_configuration_repair_uses_static_legacy_keys():
    from tools.migrations.research_configurations.payloads import (
        _repair_registered_backtest_settings,
    )

    payload = {
        "schema_version": 3,
        "shared": {"factors": []},
        "analyses": {
            "backtest": {
                "settings": {"factor_mode": "incremental"},
                "execution": {"settings": {}},
            },
        },
        "ui": {},
    }

    repaired, changed = _repair_registered_backtest_settings(payload)

    assert changed is True
    assert repaired["analyses"]["backtest"]["execution"]["settings"] == {
        "factor_mode": "incremental",
    }
    assert not any(
        module.startswith("tools.testers.backtest")
        for module in sys.modules
    )


def test_template_summary_reads_the_current_nautilus_setting_manifest():
    from server.modules.templates.summary import build_snapshot_summary

    summary = build_snapshot_summary({
        "execution": {"settings": {"factor_mode": "incremental"}},
    })

    assert summary["backtest_settings"] == ["显式字段: factor_mode"]
    assert not any(
        module.startswith("tools.testers.backtest")
        for module in sys.modules
    )


def test_snapshot_summary_reads_new_and_historical_submission_labels():
    from server.modules.templates.summary import build_snapshot_summary

    current = build_snapshot_summary({
        "execution": {"settings": {
            "product_path_selection": {
                "id": "current",
                "evaluation_session_serial": "#current",
            },
        }},
    })
    historical = build_snapshot_summary({
        "execution": {"settings": {
            "product_path_selection": {
                "id": "historical",
                "factor_tester_serial": "#historical",
            },
        }},
    })

    assert current["products"][0].startswith("#current ·")
    assert historical["products"][0].startswith("#historical ·")
