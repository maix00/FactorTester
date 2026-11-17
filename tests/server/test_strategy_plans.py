from __future__ import annotations

import pytest

from server.services.strategy_plans import normalize_strategy_plan


def test_strategy_plan_is_source_free_and_declares_kind() -> None:
    value = normalize_strategy_plan(
        [{
            "source": "profile:strategies/demo/actor.py",
            "strategy_id": "demo",
            "entrypoint": "Demo",
            "parameters": {"threshold": 2},
            "requirements": {"needs_timer_events": True},
        }],
        uploaded_paths=["strategies/demo/actor.py"],
    )[0]
    assert value["strategy_kind"] == "custom"
    assert value["parameters"] == {"threshold": 2}
    assert "source_code" not in value


def test_strategy_plan_rejects_unuploaded_or_invalid_custom_source() -> None:
    with pytest.raises(ValueError, match="not uploaded"):
        normalize_strategy_plan([{"source": "profile:strategies/demo.py"}])
    with pytest.raises(ValueError, match="strategies/<path>"):
        normalize_strategy_plan(
            [{"source": "profile:demo.py"}], uploaded_paths=["demo.py"],
        )


def test_strategy_plan_rejects_unknown_feed_event() -> None:
    with pytest.raises(ValueError, match="unknown strategy feed event"):
        normalize_strategy_plan([{
            "source": "builtin:group_quantile",
            "requirements": {
                "feed_events": ["l4"],
                "factor_bindings": {"signal": "factor:v2:" + "a" * 43},
            },
        }])


def test_strategy_plan_freezes_native_market_feed_kinds() -> None:
    value = normalize_strategy_plan([{
        "source": "builtin:group_quantile",
        "requirements": {
            "feed_events": ["quote", "trade", "book_delta", "book_snapshot"],
            "factor_bindings": {"signal": "factor:v2:" + "a" * 43},
        },
    }])[0]
    assert value["strategy_kind"] == "cross_sectional_group"
    assert value["source"] == "builtin:group_quantile"
    assert value["requirements"]["feed_events"] == [
        "book_delta", "book_snapshot", "quote", "trade",
    ]


def test_cli_builtin_plan_freezes_the_explicit_signal_reference():
    from server.jobs.planning.nautilus_strategy_families import freeze_strategy_families
    from tools.cli.core.strategy_spec import StrategySpec

    signal = "factor:v2:" + "a" * 43
    raw = {
        "source": "builtin:threshold",
        "strategy_id": "threshold",
        "parameters": {"entry": 0.5, "exit": 0.4},
        "requirements": {"factor_bindings": {"signal": signal}},
    }
    normalized = normalize_strategy_plan([StrategySpec.from_mapping(raw).normalized()])
    frozen, = freeze_strategy_families(normalized, {"factors": [{"ref": signal}]})
    assert frozen["factor_roles"] == {"signal": {"ref": signal, "alias": ""}}
    assert frozen["parameters"]["entry_threshold"] == 0.5

    with pytest.raises(ValueError, match="requires an explicit signal factor role"):
        normalize_strategy_plan([{**raw, "requirements": {}, "data": {"factor": "display-only"}}])


@pytest.mark.parametrize("source", ["builtin:long_short", "builtin:term_carry"])
def test_retired_builtin_declarations_do_not_accept_new_strategy_plans(source):
    with pytest.raises(ValueError, match="unknown strategy template"):
        normalize_strategy_plan([{"source": source}])
