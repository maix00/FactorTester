from __future__ import annotations

import importlib.util
from types import SimpleNamespace

import pytest
from alpha.factor import (
    ColumnRef,
    ContinuousAdjustmentOperator,
    SignalAlign,
    adjust_column,
)

from server.services.nautilus_bridge.replay import factor_planning, family_policy
from server.services.nautilus_bridge.replay import run_spec as run_spec_replay
from server.services.nautilus_bridge.replay import strategy as strategy_replay
from tests.server.strategy_replay_support import sizing_execution_plan
from tools.data.types import DataColumn, DataFreq

CLOSE_RAW = ColumnRef(DataColumn.CLOSE)
CLOSE = adjust_column(
    CLOSE_RAW, ContinuousAdjustmentOperator(), direction="forward",
    ratio_numerator=CLOSE_RAW, ratio_denominator=CLOSE_RAW,
)


def _strategy_frozen_settings(**overrides):
    from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
    from tests.server.test_nautilus_bridge_config import _minimal_frozen

    return _minimal_frozen(
        instrument_execution_policy=freeze_instrument_execution_policy(preset="basic").manifest(),
        **overrides,
    )


def test_factor_planning_uses_package_path_without_flat_compat_module():
    assert callable(factor_planning._compile_frozen_roots)
    assert callable(factor_planning._required_adjustment_input_plans)
    assert importlib.util.find_spec(
        "server.services.nautilus_bridge.replay.factor_plan"
    ) is None


def test_cross_sectional_screen_policy_is_frozen_in_native_rule():
    from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup

    assert family_policy._family_rule(CrossSectionalGroup(
        3, 2, "between", 0.1, 0.9,
    )) == {
        "kind": "cross_sectional_group",
        "split_count": 3,
        "group_index": 2,
        "screen_rule": "between",
        "screen_lower": 0.1,
        "screen_upper": 0.9,
        "position_policy": "rebalance_to_target",
        "rebalance_trigger": "on_factor_signal",
        "allocation_policy": "equal_notional",
    }


def test_group_position_and_rebalance_policies_are_frozen_into_rust_rule():
    from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup

    assert family_policy._family_rule(CrossSectionalGroup(
        2, 1,
        position_policy="incremental_buy_and_hold_fixed_leverage",
        rebalance_trigger="membership_change",
    )) == {
        "kind": "cross_sectional_group",
        "split_count": 2,
        "group_index": 1,
        "screen_rule": "disabled",
        "screen_lower": 0.0,
        "screen_upper": 0.0,
        "position_policy": "incremental_buy_and_hold_fixed_leverage",
        "rebalance_trigger": "membership_change",
        "allocation_policy": "equal_notional",
    }


def test_native_group_screen_settings_are_frozen_for_rust_consumer():
    from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup

    frozen = family_policy._family_rule(CrossSectionalGroup(
        2, 1, "gte", 0.5, 0.0,
    ))
    assert frozen["kind"] == "cross_sectional_group"
    assert frozen["screen_rule"] == "gte"
    assert frozen["screen_lower"] == 0.5
    assert frozen["screen_upper"] == 0.0


def test_threshold_order_policy_is_consumer_metadata_not_a_rule_field():
    from server.services.nautilus_bridge.strategy_families import ThresholdState

    family = ThresholdState(
        entry=1.0, exit=0.25, side_mode="long_only",
        quantity_rounding_policy="nearest_lot",
    )

    assert family_policy._family_rule(family) == {
        "kind": "threshold",
        "entry": 1.0,
        "exit": 0.25,
        "side_mode": "long_only",
        "threshold_mode": "absolute",
        "quantile_entry": 0.8,
        "quantile_exit": 0.6,
    }
    assert family.quantity_rounding_policy == "nearest_lot"


@pytest.mark.parametrize(("rule", "lower", "upper"), [
    ("unknown", 0.0, 1.0),
    ("between", 2.0, 1.0),
    ("gte", float("nan"), 1.0),
])
def test_cross_sectional_screen_policy_rejects_invalid_bounds(rule, lower, upper):
    from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup

    with pytest.raises(ValueError):
        CrossSectionalGroup(2, 1, rule, lower, upper)


def test_alpha_plan_preserves_explicit_source_bar_window():
    def opened(*bar_types):
        return {str(i): (None, None, {"bar_type": bar_type}, None)
                for i, bar_type in enumerate(bar_types)}

    minute = "T2403.CFFEX-1-MINUTE-LAST-EXTERNAL"
    thirty_minutes = "T2403.CFFEX-30-MINUTE-LAST-EXTERNAL"
    frequency = factor_planning._source_frequency(opened(thirty_minutes))
    spec, _ = factor_planning._compile_frozen_roots(
        {"factor": CLOSE.rolling(60).mean()}, ("T",), None,
        source_freq=frequency, factor_mode="incremental",
    )
    assert next(node for node in spec["nodes"] if node["kind"] == "rolling")["window"] == 60
    daily = factor_planning._source_frequency(opened("T2403.CFFEX-1-DAY-LAST-EXTERNAL"))
    assert daily == DataFreq.DAY1
    with pytest.raises(ValueError, match="single positive Bar frequency"):
        factor_planning._source_frequency(opened(minute, thirty_minutes))
    with pytest.raises(ValueError, match="time-aggregated"):
        factor_planning._source_frequency(opened("T2403.CFFEX-1-TICK-LAST-EXTERNAL"))


def test_nautilus_alpha_plan_freezes_signal_cadence_from_actual_source_frequency():
    from tools.data.types import DataFreq

    expression = SignalAlign(
        CLOSE, "2m", end_session_skip=True, end_session_gap="3h",
    )
    spec, _ = factor_planning._compile_frozen_roots(
        {"signal": expression}, ("T",), None,
        source_freq=DataFreq.MIN1, factor_mode="incremental",
    )
    signal = next(node for node in spec["nodes"] if node["kind"] == "signal")

    assert signal["observed_period"] == 2
    assert signal["gap_ns"] == 10_800_000_000_000
    assert spec["adjustment_operators"][0]["price_basis"] == (
        "previous_trading_day_close"
    )


def test_signal_schedule_is_frozen_and_parsed_for_alpha_calendar_events():
    from server.services.nautilus_bridge.config import parse_frozen_signal_schedule
    from server.services.configuration_authoring.signal_schedule import freeze_signal_schedule
    from server.services.nautilus_bridge.run_spec import _authoring_setting_disposition

    raw = {"signal_freq": "1d", "basepoint": "last", "end_session_skip": False}
    frozen = freeze_signal_schedule(raw)
    assert frozen == {
        "frequency": "1d", "basepoint": "last", "daily_basepoint": None,
        "end_session_skip": False, "scope_anchor": "end",
    }
    assert parse_frozen_signal_schedule(frozen).manifest() == frozen
    assert _authoring_setting_disposition(
        "signal_freq", "1d", raw, source_adapter_available=True,
    )[0] == "mapped"
    assert _authoring_setting_disposition(
        "end_session_gap", "3h", raw, source_adapter_available=True,
    )[0] == "not_applicable"

    daily = freeze_signal_schedule({
        "signal_freq": "1d", "daily_basepoint": "15:00:00",
    })
    assert daily == {
        "frequency": "1d", "basepoint": "last",
        "daily_basepoint": "15:00:00", "end_session_skip": False,
        "scope_anchor": "end",
    }
    assert parse_frozen_signal_schedule(daily).manifest() == daily

    intraday = freeze_signal_schedule({
        "signal_freq": "30m", "end_session_skip": True,
        "end_session_gap": "3h",
    })
    assert intraday == {
        "frequency": "30m", "basepoint": "last",
        "daily_basepoint": None, "end_session_skip": True,
        "scope_anchor": "start", "end_session_gap_ns": 10_800_000_000_000,
    }
    assert parse_frozen_signal_schedule(intraday).manifest() == intraday
    assert _authoring_setting_disposition(
        "end_session_skip", True,
        {"signal_freq": "30m", "end_session_skip": True,
         "end_session_gap": "3h"}, source_adapter_available=True,
    )[0] == "mapped"

    daily_skip = freeze_signal_schedule({
        "signal_freq": "1d", "end_session_skip": True,
        "end_session_gap": "3h",
    })
    assert daily_skip["end_session_skip"] is False
    assert _authoring_setting_disposition(
        "end_session_skip", True,
        {"signal_freq": "1d", "end_session_skip": True,
         "end_session_gap": "3h"}, source_adapter_available=True,
    )[0] == "not_applicable"

    with pytest.raises(ValueError, match="daily_basepoint"):
        freeze_signal_schedule({"signal_freq": "30m", "daily_basepoint": "15:00:00"})
    with pytest.raises(ValueError, match="daily_basepoint"):
        freeze_signal_schedule({"signal_freq": "1d", "daily_basepoint": "not-a-clock"})
    with pytest.raises(ValueError, match="end_session_gap"):
        freeze_signal_schedule({
            "signal_freq": "30m", "end_session_skip": True,
            "end_session_gap": "0s",
        })


@pytest.mark.parametrize("schedule_kind", ["daily_clock", "session_gap"])
def test_run_spec_signal_schedule_uses_alpha_rust_signal_node(schedule_kind):
    import json
    from datetime import date

    import numpy as np
    import pandas as pd
    from alpha import FactorPlanState

    from server.services.nautilus_bridge.config import FrozenSignalSchedule
    from server.services.nautilus_bridge.session_calendar import (
        TradingCalendarWindow,
        TradingSession,
    )

    timezone = "Asia/Shanghai"
    session_start = pd.Timestamp("2026-01-05 09:30", tz=timezone).tz_convert("UTC")
    session_end = pd.Timestamp("2026-01-05 15:00", tz=timezone).tz_convert("UTC")
    session = TradingSession(
        date(2026, 1, 5), session_start.value, session_end.value, 6,
    )
    calendar = TradingCalendarWindow((session,), timezone=timezone)
    spec = {
        "columns": ["CLOSE"],
        "nodes": [{"kind": "column", "index": 0}],
        "keys": ["source"],
        "outputs": [0],
    }
    slots = {"factor:v2:" + "a" * 43: 0}

    if schedule_kind == "daily_clock":
        schedule = FrozenSignalSchedule(
            "1d", "last", "end", daily_basepoint="09:32:00",
        )
        source_freq = DataFreq.MIN1
        timestamps = [
            pd.Timestamp(f"2026-01-05 09:{minute:02d}", tz=timezone)
            .tz_convert("UTC").value
            for minute in (30, 31, 32, 33, 34)
        ]
        values = [1.0, 2.0, 3.0, 99.0, 100.0]
        expected = [np.nan, np.nan, 3.0, 3.0, 3.0]
    else:
        schedule = FrozenSignalSchedule(
            "2m", "last", "start", end_session_skip=True,
            end_session_gap_ns=3 * 60 * 60 * 1_000_000_000,
        )
        source_freq = DataFreq.MIN1
        timestamps = [
            pd.Timestamp(value, tz=timezone).tz_convert("UTC").value
            for value in (
                "2026-01-05 09:30", "2026-01-05 09:31", "2026-01-05 09:32",
                "2026-01-05 13:00", "2026-01-05 13:01", "2026-01-05 13:02",
            )
        ]
        values = [1.0, 2.0, 3.0, 100.0, 101.0, 102.0]
        expected = [np.nan, 2.0, 2.0, 2.0, 101.0, 101.0]

    factor_ref = next(iter(slots))
    spec, slots = factor_planning._append_signal_schedule_outputs(
        spec, slots, [factor_ref], schedule, calendar, source_freq=source_freq,
    )
    output_slot = slots[factor_ref]
    output_node = spec["outputs"][output_slot]
    node = spec["nodes"][output_node]
    assert node["kind"] == "signal"
    assert node["child"] == 0
    if schedule_kind == "daily_clock":
        assert node["sessions"][0][2] == pd.Timestamp(
            "2026-01-05 09:32", tz=timezone,
        ).tz_convert("UTC").value
    else:
        assert node["observed_period"] == 2
        assert node["gap_ns"] == schedule.end_session_gap_ns

    rust_spec = {
        "columns": spec["columns"],
        "nodes": spec["nodes"],
        "outputs": [spec["outputs"][output_slot]],
    }
    state = FactorPlanState(json.dumps(rust_spec), 1)
    actual = [
        state.update_at(timestamp, np.array([value], dtype=np.float64))[0]
        for timestamp, value in zip(timestamps, values, strict=True)
    ]
    np.testing.assert_equal(np.asarray(actual).reshape(-1), expected)


def test_strategy_replay_uses_frozen_catalog_frequency_before_compilation(monkeypatch, tmp_path):
    from nautilus_trader import _libnautilus

    from server.services.nautilus_bridge.strategy_families import ThresholdState

    monkeypatch.setattr(_libnautilus, "attach_factor_family", lambda **kwargs: None, raising=False)
    from types import SimpleNamespace
    monkeypatch.setattr(strategy_replay, "_load_input", lambda _: (
        None, None, {
            "bar_type": "T2403.CFFEX-30-MINUTE-LAST-EXTERNAL",
            "selected_count": 1,
        },
        SimpleNamespace(id="T2403.CFFEX"),
    ))
    monkeypatch.setattr(strategy_replay, "preflight_catalogs", lambda *args, **kwargs: None)
    class StopAfterCompilation(Exception): pass
    original = factor_planning._compile_frozen_roots
    def check_compile(expressions, products, calendar, **kwargs):
        spec, _ = original(expressions, products, calendar, **kwargs)
        assert next(node for node in spec["nodes"] if node["kind"] == "rolling")["window"] == 60
        raise StopAfterCompilation
    monkeypatch.setattr(factor_planning, "_compile_frozen_roots", check_compile)
    with pytest.raises(StopAfterCompilation):
        strategy_replay.run_strategy_families_replay(
            inputs={"T": object()}, output_dir=tmp_path,
            execution_plan=sizing_execution_plan(1_000_000, ("s",)),
            strategies=[{"strategy_id": "s", "factor_bindings": {"signal": CLOSE.rolling(60).mean()},
                         "factor_refs": {"signal": "factor:v2:" + "a" * 43},
                         "family": ThresholdState(1, 0)}],
        )


def test_frozen_node_bar_budget_is_total_across_products(monkeypatch, tmp_path):
    from nautilus_trader import _libnautilus

    from server.services.nautilus_bridge.strategy_families import ThresholdState

    monkeypatch.setattr(_libnautilus, "attach_factor_family", lambda **kwargs: None, raising=False)
    monkeypatch.setattr(strategy_replay, "_load_input", lambda product: (
        tmp_path / product, None,
        {"selected_count": 6, "first_available_ns": 1, "last_available_ns": 2},
        SimpleNamespace(id=f"{product}.CFFEX"),
    ))
    monkeypatch.setattr(factor_planning, "_compile_frozen_roots",
                        lambda *args, **kwargs: pytest.fail("budget must be checked before compilation"))
    strategies = [{"strategy_id": "s", "factor_bindings": {"signal": CLOSE},
                   "factor_refs": {"signal": "factor:v2:" + "a" * 43},
                   "family": ThresholdState(1, 0)}]
    with pytest.raises(ValueError, match="exceed the explicit replay bar cap"):
        strategy_replay.run_strategy_families_replay(
            inputs={"T": "T", "TL": "TL"}, strategies=strategies,
            output_dir=tmp_path, max_bars=10, max_total_bars=10,
            execution_plan=sizing_execution_plan(1_000_000, ("s",)),
        )


def _typed_treasury_catalogs(root):
    """Write the route receipt; these plan tests replace the native reader."""
    import json
    from traderesearch_data.nautilus import (
        CatalogMemberRef, CatalogSet, ExecutionRouteRef, SignalCatalogRef,
    )

    folder = root / "signal"
    folder.mkdir()
    signal = SignalCatalogRef(
        authority="fixture", bundle_id="fixture", member_id="signal",
        series_ref="T", product_ref="T", source_product_ref="T",
        instrument_id="T.SIGNAL", catalog_dir=folder, bar_type="signal-bar", price_basis="raw",
    )
    contract = CatalogMemberRef(
        authority="fixture", bundle_id="fixture", member_id="physical",
        product_ref="T", source_product_ref="T", contract_uid="CFFEX|F|T|2403",
        catalog_dir=root / "physical", bar_type="physical-bar",
    )
    observed = {
        "effective_at_ns": 1, "observed_at_ns": 2, "mapping_ref": "fixture-map",
        "availability_basis": "source_timestamp",
    }
    route = ExecutionRouteRef(signal_ref=signal, execution_ref=contract, **observed)
    (folder / "factor_tester_signal_catalog_receipt.json").write_text(json.dumps({
        "bundle_id": signal.bundle_id, "member_id": signal.member_id,
        "instrument_id": signal.instrument_id, "bar_type": signal.bar_type,
        "signal_product_ref": signal.product_ref, "series_ref": signal.series_ref,
        "price_basis": signal.price_basis,
        "route_observations": [{**observed, "contract_uid": contract.contract_uid}],
    }))
    return CatalogSet((contract,), (signal,), (route,))


def _mock_treasury_staging(monkeypatch, root):
    catalogs = _typed_treasury_catalogs(root)
    monkeypatch.setattr(
        "server.services.nautilus_bridge.catalog_staging.stage_run_spec_catalogs",
        lambda **_: catalogs,
    )
    return {
        "catalog_staging": [{"role": "signal", "paths": ["T"]}],
        "source_adapter": {"frequency": "MIN1"},
        "max_input_bars": 8,
    }


def test_strategy_family_resolves_multiple_factor_roles(monkeypatch, tmp_path):
    class Resolver:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def resolve(self, *, factor_ref="", alias=""):
            return SimpleNamespace(expr=CLOSE_RAW)

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver",
        Resolver,
    )
    captured = {}
    monkeypatch.setattr(
        run_spec_replay, "run_strategy_families_replay",
        lambda **kwargs: captured.update(kwargs) or {"ok": True},
    )
    job_spec = {
        "_owner": "alice",
        "run_spec": {"configuration": {"shared": {"factors": [{"ref": "a"}]},
            "analyses": {"backtest": {"execution": {"nautilus_contract": {"settings": _strategy_frozen_settings()}}}}}},
    }
    plan = {
        "strategy_families": [{
            "kind": "cross_sectional_group",
            "parameters": {
                "split_count": 2, "group_index": 1,
                "screen_rule": "between", "screen_lower": -0.25,
                "screen_upper": 0.75,
                "margin_target_ratio": 0.02,
            },
            "factor_roles": {
                "signal": {"ref": "factor:v2:" + "a" * 43},
                "screen": {"ref": "factor:v2:" + "c" * 43},
            },
        }],
        **_mock_treasury_staging(monkeypatch, tmp_path),
    }
    result = run_spec_replay.run_strategy_family_run_spec(
        job_spec=job_spec, plan=plan, output_dir=tmp_path / "out",
    )
    assert result == {"ok": True}
    consumer = captured["strategies"][0]
    assert consumer["margin_target_ratio"] == 0.02
    assert sorted(consumer["factor_bindings"]) == ["screen", "signal"]
    assert consumer["factor_refs"] == {
        "signal": "factor:v2:" + "a" * 43,
        "screen": "factor:v2:" + "c" * 43,
    }
    assert consumer["family"].split_count == 2
    assert consumer["family"].group_index == 1
    assert consumer["family"].screen_rule == "between"
    assert consumer["family"].screen_lower == -0.25
    assert consumer["family"].screen_upper == 0.75
    assert captured["max_total_bars"] == 8


def test_threshold_run_spec_resolves_entry_and_exit_factor_roles(monkeypatch, tmp_path):

    class Resolver:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def resolve(self, *, factor_ref="", alias=""):
            return SimpleNamespace(expr=CLOSE_RAW)

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver",
        Resolver,
    )
    captured = {}
    monkeypatch.setattr(
        run_spec_replay, "run_strategy_families_replay",
        lambda **kwargs: captured.update(kwargs) or {"ok": True},
    )
    refs = {
        role: "factor:v2:" + char * 43
        for role, char in (("signal", "a"), ("entry", "b"), ("exit", "c"))
    }
    job_spec = {
        "_owner": "alice",
        "run_spec": {"configuration": {"shared": {
            "factors": [{"ref": ref} for ref in refs.values()],
        }, "analyses": {"backtest": {"execution": {
            "nautilus_contract": {"settings": _strategy_frozen_settings()},
        }}}}},
    }
    plan = {
        "strategy_families": [{
            "kind": "threshold",
            "parameters": {
                "threshold_mode": "cross_section_quantile",
                "quantile_entry": 0.75,
                "quantile_exit": 0.4,
            },
            "factor_roles": {
                role: {"ref": ref} for role, ref in refs.items()
            },
        }],
        **_mock_treasury_staging(monkeypatch, tmp_path),
    }

    assert run_spec_replay.run_strategy_family_run_spec(
        job_spec=job_spec, plan=plan, output_dir=tmp_path / "threshold-out",
    ) == {"ok": True}
    consumer = captured["strategies"][0]
    assert set(consumer["factor_bindings"]) == {"signal", "entry", "exit"}
    assert consumer["family"].threshold_mode == "cross_section_quantile"
    assert consumer["family"].quantile_entry == 0.75
    assert consumer["family"].quantile_exit == 0.4


@pytest.mark.parametrize(("kind", "role", "parameters"), [
    ("threshold", "entry", {}),
    ("cross_sectional_group", "ranking", {"split_count": 2, "group_index": 1}),
])
def test_run_spec_requires_explicit_signal_role(monkeypatch, tmp_path, kind, role, parameters):

    class Resolver:
        def __init__(self, **kwargs):
            pass

        def resolve(self, *, factor_ref="", alias=""):
            pytest.fail("an invalid strategy must fail before resolving the factor")

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver",
        Resolver,
    )
    ref = "factor:v2:" + "b" * 43
    job_spec = {
        "_owner": "alice",
        "run_spec": {"configuration": {"shared": {"factors": [{"ref": ref}]},
            "analyses": {"backtest": {"execution": {
                "nautilus_contract": {"settings": _strategy_frozen_settings()},
            }}}}},
    }
    plan = {
        "strategy_families": [{
            "kind": kind,
            "parameters": parameters,
            "factor_roles": {role: {"ref": ref}},
        }],
        **_mock_treasury_staging(monkeypatch, tmp_path),
    }

    with pytest.raises(ValueError, match="explicit signal factor role"):
        run_spec_replay.run_strategy_family_run_spec(
            job_spec=job_spec, plan=plan, output_dir=tmp_path / "no-signal",
        )


@pytest.mark.parametrize("requested", [None, [], ["backtest_report"]])
def test_strategy_family_compiles_run_spec_execution_plan(
    monkeypatch, tmp_path, requested,
):

    class Resolver:
        def __init__(self, **kwargs): pass
        def resolve(self, *, factor_ref="", alias=""):
            return SimpleNamespace(expr=CLOSE_RAW)

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver", Resolver,
    )
    captured = {}
    monkeypatch.setattr(
        run_spec_replay, "run_strategy_families_replay",
        lambda **kwargs: captured.update(kwargs) or {"ok": True},
    )
    settings = _strategy_frozen_settings()
    job_spec = {
        "run_spec": {"configuration": {
            "shared": {"factors": [{"ref": "a"}]},
            "analyses": {"backtest": {"execution": {
                "nautilus_contract": {
                    "settings": settings,
                    "report_analysis": {"enabled": True, "evaluation_split_date": "2025-04-01"},
                },
            }}},
        }},
    }
    if requested is not None:
        job_spec["run_spec"]["output_requests"] = requested
    plan = {
        "strategy_families": [{
            "kind": "threshold", "parameters": {"entry_threshold": 1, "exit_threshold": 0},
            "factor_roles": {"signal": {"ref": "factor:v2:" + "a" * 43}},
        }],
        **_mock_treasury_staging(monkeypatch, tmp_path),
    }
    run_spec_replay.run_strategy_family_run_spec(job_spec=job_spec, plan=plan, output_dir=tmp_path)
    assert captured["execution_plan"] is not None
    assert captured["evaluation_split_date"] == "2025-04-01"
    assert captured["report_outputs"] == frozenset(requested or ())


@pytest.mark.parametrize(("warmup", "expected_start"), [
    ({"mode": "auto"}, "2025-04-01T01:00:00Z"),
    ({"mode": "custom", "data_start_utc": "2024-01-02T01:30:00Z"}, "2024-01-02T01:30:00+00:00"),
    ({"mode": "disabled", "diagnostic_only": True}, "2025-04-01T01:00:00Z"),
    ({"mode": "custom", "data_start_utc": "2025-04-02T01:00:00Z"}, None),
])
def test_frozen_warmup_controls_staging_window(monkeypatch, tmp_path, warmup, expected_start):

    class Resolver:
        def __init__(self, **kwargs): pass
        def resolve(self, **kwargs): return SimpleNamespace(expr=CLOSE_RAW)

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver", Resolver,
    )
    calls = {}
    monkeypatch.setattr(
        "server.services.nautilus_bridge.catalog_staging.stage_run_spec_catalogs",
        lambda **kwargs: calls.update(kwargs) or _typed_treasury_catalogs(tmp_path),
    )
    monkeypatch.setattr(run_spec_replay, "run_strategy_families_replay", lambda **kwargs: kwargs)
    settings = _strategy_frozen_settings(factor_warmup=warmup)
    job_spec = {"run_spec": {"configuration": {
        "shared": {"factors": []},
        "analyses": {"backtest": {"execution": {"nautilus_contract": {"settings": settings}}}},
    }}}
    source_binding = {"target": {"manager_id": "manager-a", "node_id": "node-a"}, "inputs": []}
    plan = {
        "strategy_families": [{"kind": "threshold", "parameters": {},
                     "factor_roles": {"signal": {"ref": "factor:v2:" + "a" * 43}}}],
        "source_adapter": {"member_key": "source", "frequency": "MIN1"},
        "run_window": {"start": settings["start_utc"], "end": settings["end_utc"]},
        "catalog_staging": [{"role": "signal", "paths": ["T"]},
                            {"role": "execution", "paths": ["T"]}],
        "session_calendar": object(),
        "max_input_bars": 1234,
        "execution_binding": source_binding,
    }
    if expected_start is None:
        with pytest.raises(ValueError, match="custom warmup starts after the run window"):
            run_spec_replay.run_strategy_family_run_spec(job_spec=job_spec, plan=plan, output_dir=tmp_path)
        assert calls == {}
        return
    result = run_spec_replay.run_strategy_family_run_spec(job_spec=job_spec, plan=plan, output_dir=tmp_path)
    assert calls["start_utc"] == expected_start
    assert calls["end_utc"] == settings["end_utc"]
    assert calls["max_input_bars"] == result["max_total_bars"] == 1234
    assert calls["execution_binding"] is source_binding
    assert calls["performance_start_utc"] == result["execution_plan"].start_utc
    if warmup["mode"] == "auto":
        assert calls["history_requirement"]["combined"] == {
            "source_bars": 0, "trading_days": 0, "elapsed_ns": 0,
            "full_partitions": 0, "blockers": [],
        }
    else:
        assert calls["history_requirement"] is None
    assert result["execution_plan"].start_utc == "2025-04-01T01:00:00+00:00"


def test_custom_warmup_preserves_earlier_frozen_portable_tape(monkeypatch, tmp_path):

    class Resolver:
        def __init__(self, **kwargs): pass
        def resolve(self, **kwargs): return SimpleNamespace(expr=CLOSE_RAW)

    monkeypatch.setattr("server.modules.shared.run_spec_resolution.factors.RunFactorResolver", Resolver)
    captured = {}
    monkeypatch.setattr(
        "server.services.nautilus_bridge.catalog_staging.stage_run_spec_catalogs",
        lambda **kwargs: captured.update(kwargs) or _typed_treasury_catalogs(tmp_path),
    )
    monkeypatch.setattr(run_spec_replay, "run_strategy_families_replay", lambda **kwargs: kwargs)
    settings = _strategy_frozen_settings(factor_warmup={"mode": "custom", "data_start_utc": "2024-01-02T01:30:00Z"})
    job_spec = {"run_spec": {"configuration": {
        "shared": {"factors": []},
        "analyses": {"backtest": {"execution": {"nautilus_contract": {"settings": settings}}}},
    }}}
    plan = {
        "strategy_families": [{"kind": "threshold", "parameters": {},
                     "factor_roles": {"signal": {"ref": "factor:v2:" + "a" * 43}}}],
        "source_adapter": {"member_key": "source", "frequency": "MIN1"},
        "run_window": {"start": "2023-11-01T00:00:00Z", "end": settings["end_utc"]},
        "catalog_staging": [{"role": "signal", "paths": ["T"]},
                            {"role": "execution", "paths": ["T"]}],
        "session_calendar": object(),
    }
    result = run_spec_replay.run_strategy_family_run_spec(job_spec=job_spec, plan=plan, output_dir=tmp_path)
    assert captured["start_utc"] == "2023-11-01T00:00:00Z"
    assert result["execution_plan"].start_utc == "2025-04-01T01:00:00+00:00"


@pytest.mark.parametrize("pre_staged", [False, True])
def test_native_runspec_rejects_physical_only_catalogs(monkeypatch, tmp_path, pre_staged):
    layout = {"T": {"catalog_dir": str(tmp_path / "physical"), "contract_uid": "CFFEX|F|T|2403"}}
    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver",
        lambda **_: SimpleNamespace(resolve=lambda **_: SimpleNamespace(expr=CLOSE_RAW)),
    )
    monkeypatch.setattr(
        "server.services.nautilus_bridge.catalog_staging.stage_run_spec_catalogs",
        lambda **_: layout,
    )
    settings = _strategy_frozen_settings(factor_warmup={"mode": "disabled", "diagnostic_only": True})
    plan = {
        "strategy_families": [{
            "kind": "threshold", "parameters": {}, "strategy_id": "t",
            "factor_roles": {"signal": {"ref": "factor:v2:" + "a" * 43}},
        }],
        "catalog_staging": [{"role": "signal", "paths": ["T"]}],
        "run_window": {"start": settings["start_utc"], "end": settings["end_utc"]},
    }
    if pre_staged:
        plan["catalog_inputs"] = layout
    job_spec = {"run_spec": {"configuration": {"shared": {}, "analyses": {
        "backtest": {"execution": {"nautilus_contract": {"settings": settings}}},
    }}}}
    error = ("cannot accept prebuilt catalog inputs" if pre_staged
             else "requires typed signal catalogs and physical execution routes")
    with pytest.raises(ValueError, match=error):
        run_spec_replay.run_strategy_family_run_spec(job_spec=job_spec, plan=plan, output_dir=tmp_path)


def test_strategy_family_engine_uses_frozen_venues(monkeypatch):
    plan = SimpleNamespace(
        venues=[{"name": "CFFEX"}, {"name": "SHFE"}],
        strategy_venue_bindings=[
            {"strategy_id": "s1", "venue_ids": ["CFFEX", "SHFE"]},
        ],
    )
    calls = {}
    monkeypatch.setattr(
        "server.services.nautilus_bridge.engine_factory.build_backtest_engine",
        lambda plan, instruments, trader_id, **kwargs: calls.update(
            plan=plan, instruments=instruments, trader_id=trader_id,
            **kwargs,
        ) or "engine",
    )
    engine = family_policy._build_strategy_family_engine(plan, ["i"])
    assert engine == "engine"
    assert calls["plan"].venues == plan.venues
    assert calls["instruments"] == {"s1": ["i"]}
    assert calls["bypass_logging"] is False


def test_multiple_strategy_run_spec_resolves_same_frozen_factor_once(monkeypatch,tmp_path):
    calls=[];captured={}
    class Resolver:
        def __init__(self,**kwargs):pass
        def resolve(self,**kwargs):calls.append(kwargs);return SimpleNamespace(expr=CLOSE_RAW)
    monkeypatch.setattr('server.modules.shared.run_spec_resolution.factors.RunFactorResolver',Resolver)
    monkeypatch.setattr(run_spec_replay,'run_strategy_families_replay',lambda **kwargs:captured.update(kwargs) or {'ok':True})
    ref='factor:v2:'+'a'*43
    plan={'strategy_families':[dict(strategy_id=f'Group-{i}',kind='cross_sectional_group',
        parameters={'split_count':2,'group_index':i},factor_roles={'signal':{'ref':ref}}) for i in (1,2)],
        **_mock_treasury_staging(monkeypatch, tmp_path)}
    job_spec={'_owner':'alice','run_spec':{'configuration':{'shared':{'factors':[{'ref':ref}]},
        'analyses':{'backtest':{'execution':{'nautilus_contract':{'settings':_strategy_frozen_settings()}}}}}}}
    result=run_spec_replay.run_strategy_family_run_spec(job_spec=job_spec,plan=plan,output_dir=tmp_path/'out')
    assert result=={'ok':True} and len(calls)==1
    assert len(captured['strategies'])==2
    assert captured['strategies'][0]['factor_bindings']['signal'] is captured['strategies'][1]['factor_bindings']['signal']


@pytest.mark.parametrize('settings', [None, 'invalid', [], 0])
def test_strategy_job_rejects_missing_execution_before_factor_resolution(monkeypatch, tmp_path, settings):
    monkeypatch.setattr('server.modules.shared.run_spec_resolution.factors.RunFactorResolver',
                        lambda **kwargs: pytest.fail('factor resolution must not run'))
    monkeypatch.setattr('server.services.nautilus_bridge.catalog_staging.stage_run_spec_catalogs',
                        lambda **kwargs: pytest.fail('market data must not be staged'))
    job_spec = {'run_spec': {'configuration': {'analyses': {'backtest': {'execution': {
        'nautilus_contract': {'settings': settings}}}}}}}
    with pytest.raises(ValueError, match='requires frozen Nautilus execution settings'):
        run_spec_replay.run_strategy_family_run_spec(job_spec=job_spec, plan={}, output_dir=tmp_path)


def test_overlapping_netting_targets_fail_before_engine_construction(monkeypatch):
    import pytest
    instrument=SimpleNamespace(id=SimpleNamespace(venue='CFFEX',__str__=lambda self:'T.CFFEX'))
    plan=SimpleNamespace(venues=[{'name':'CFFEX','oms_type':'NETTING'}])
    monkeypatch.setattr('server.services.nautilus_bridge.engine_factory.build_backtest_engine',lambda *a,**kw:pytest.fail('no engine should be constructed'))
    with pytest.raises(ValueError,match='HEDGING'):
        family_policy._build_strategy_family_engine(plan,[instrument],by_strategy={'A':[instrument],'B':[instrument]})


def test_alpha_family_bar_window_compiles_to_native_plan():
    from alpha.factor import FactorFamily
    from alpha.factor.compiler.spec import to_plan_spec
    class VersionProbe(FactorFamily):
        @staticmethod
        def factor_expr():
            return SignalAlign(ColumnRef(DataColumn.CLOSE).rolling(20).mean(), '30m')

    factor = VersionProbe.get_factor(owner_ref='principal:alice')
    spec=to_plan_spec([factor.expression],products=('T','TL'))
    assert spec is not None
    rolling=[x for x in spec['nodes'] if x['kind']=='rolling']
    assert len(rolling)==1 and rolling[0]['window']==20
    assert len([x for x in spec['nodes'] if x['kind']=='signal'])==1
