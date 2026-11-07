from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from server.jobs.planning.grouped_research.strategy_plan import (
    apply_custom_strategy_overrides,
    strategy_aliases_for_plan,
    strategy_plan_from_payload,
)


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def test_plan_parser_prefers_frozen_strategy_plan_and_filters_invalid_entries():
    plan = [{"strategy_id": "trend"}, None, "invalid"]
    assert strategy_plan_from_payload({
        "strategy_plan": plan,
        "strategy_specs": [{"strategy_id": "other"}],
    }) == [plan[0]]


def test_plan_aliases_resolve_uploaded_source_names_and_reject_collisions():
    plan = [
        {"source_name": "profile:strategies/trend.py"},
        {"strategy_id": "carry"},
    ]
    assert strategy_aliases_for_plan(plan, ["trend", "carry"]) == {
        0: "trend", 1: "carry",
    }
    with pytest.raises(ValueError, match="multiple strategy specs"):
        strategy_aliases_for_plan(
            [{"strategy_id": "trend"}, {"strategy_id": "trend"}],
            ["trend"],
        )


def test_custom_scope_does_not_change_builtin_strategy_settings():
    settings = {"custom": {"base": 1}, "builtin": {"base": 2}}
    result = apply_custom_strategy_overrides(
        settings,
        [
            {"strategy_kind": "custom"},
            {"strategy_kind": "cross_sectional_group"},
        ],
        {0: "custom", 1: "builtin"},
        overrides={"fee_rate": 0.001},
        product_mask=["AL.SHF", "AL.SHF", " CU.SHF "],
    )
    assert result["custom"] == {
        "base": 1,
        "fee_rate": 0.001,
        "product_mask_names": ("AL.SHF", "CU.SHF"),
    }
    assert result["builtin"] == {"base": 2}


def test_group_research_plan_import_does_not_load_native_strategy_runtime():
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "from server.jobs.planning import grouped_research; "
                "assert callable(grouped_research.prepare_group_run_spec); "
                "assert 'server.jobs.planning.grouped_research."
                "strategy_plan' in sys.modules; "
                "assert 'server.jobs.planning.grouped_research."
                "strategy_plan_runtime' not in sys.modules"
            ),
        ],
        cwd=REPOSITORY_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert probe.returncode == 0, probe.stderr

    source = (REPOSITORY_ROOT / "server/jobs/planning/grouped_research/strategy_plan.py")
    source = source.read_text(encoding="utf-8")
    assert "tools.testers.backtest.engines.native" not in source
