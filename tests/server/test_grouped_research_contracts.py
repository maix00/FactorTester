"""Grouped RunSpec planning and result projection contract tests."""

from __future__ import annotations

import uuid

import pandas as pd
import pytest

from server.jobs.planning.grouped_research import settings as settings_module
from server.jobs.report_outputs.grouped_research.projection import serialize_event_execution
from tools.products.Product import Product


@pytest.mark.parametrize(
    ("evaluation_split", "group_split"),
    [("2025-06-30", None), ("2025-06-30", "2025-09-30"), (None, None)],
)
def test_group_run_preserves_configured_evaluation_split(
    monkeypatch, evaluation_split, group_split,
):
    from server.jobs.planning.grouped_research import preparation

    monkeypatch.setattr(
        preparation, "resolve_group_strategy_settings", lambda *_args, **_kwargs: {},
    )
    monkeypatch.setattr(
        preparation, "build_group_owner_rows",
        lambda *_args, **_kwargs: [{"group_id": "g1", "strategy_id": "g1"}],
    )
    monkeypatch.setattr(
        preparation, "strategy_configuration_id", lambda *_args: "configuration-1",
    )
    execution_settings = {
        "start_date": "2025-01-01",
        "end_date": "2025-12-31",
    }
    if evaluation_split:
        execution_settings["evaluation_split"] = evaluation_split
    group = {"id": "g1"}
    if group_split:
        group["evaluation_split"] = group_split
    payload = {
        "groups": [group],
        "execution": {"settings": execution_settings},
    }

    prepared = preparation.prepare_group_run_spec(payload)

    assert prepared["evaluation_split"] == evaluation_split
    assert prepared["resolved_backtest_settings"]["g1"]["evaluation_split"] == (
        group_split or evaluation_split
    )
    assert "run_registry" not in prepared
    assert "market_rule_fallback" not in prepared


def _product() -> Product:
    return Product(name=f"P-{uuid.uuid4().hex}", point_value=1, currency="CNY")


class _FakeSelection:
    def __init__(self, selection_id: str, products: list[Product]) -> None:
        self.selection_id = selection_id
        self._products = products

    @property
    def products(self):
        return self._products


class _FakeFactor:
    """Stands in for the resolved Factor/FactorExpr evaluation contract."""

    def __init__(self, table: pd.DataFrame) -> None:
        self._table = table
        self.table = table
        self.last_products: list[Product] | None = None

    def evaluate(self, products, **kwargs) -> None:
        self.last_products = list(products)
        self.table = self._table


def test_resolve_group_strategy_settings_converts_index_and_resolves_objects(monkeypatch):
    p1, p2 = _product(), _product()
    selection = _FakeSelection("sel-1", [p1, p2])
    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products.selection_for_product_path_selection",
        lambda data, selection_id, *, page_uuid: selection,
    )

    factor_table = pd.DataFrame({p1: [1.0], p2: [2.0]})
    factor = _FakeFactor(factor_table)
    entry_factor = _FakeFactor(factor_table)
    exit_factor = _FakeFactor(factor_table)
    page_factors_dict = {
        "FactorA": factor,
        "EntryFactor": entry_factor,
        "ExitFactor": exit_factor,
    }

    g = {
        "id": "group-1",
        "product_path_selection_id": "sel-1",
        "factor_candidate_refs": ["FactorA"],
        "factorRoleBindings": {
            "entry": "EntryFactor",
            "exit": {"factor_ref": "ExitFactor"},
        },
        "splitCount": 5,
        "groupIndex": 2,  # 1-based
    }
    selection_cache: dict = {}
    settings = settings_module.resolve_group_strategy_settings(
        g, resolved_backtest_settings={"group-1": {"engine_mode": "basic"}},
        fallback_group_settings={}, page_uuid="page-1", data={}, page_factors_dict=page_factors_dict,
        selection_cache=selection_cache,
    )

    assert settings["split_count"] == 5
    assert settings["group_index"] == 1  # 0-based
    assert settings["engine_mode"] == "basic"
    assert settings["product_path_selection"] is selection
    assert selection_cache["sel-1"] is selection

    assert settings["factor"] is factor
    assert settings["factor_role_bindings"] == {
        "entry": entry_factor,
        "exit": exit_factor,
    }


def test_resolve_group_strategy_settings_accepts_assisted_product_group_ref(
    monkeypatch,
):
    product = _product()
    selection = _FakeSelection("product-group:day", [product])
    resolved_ids: list[str] = []

    def resolve_selection(data, selection_id, *, page_uuid):
        del data, page_uuid
        resolved_ids.append(selection_id)
        return selection

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products."
        "selection_for_product_path_selection",
        resolve_selection,
    )
    factor = _FakeFactor(pd.DataFrame({product: [1.0]}))
    group = {
        "id": "group-1",
        "name": "SgCCS 五分位1",
        "product_path_selection": {"group_ref": "product-group:day"},
        "factor_candidate_refs": ["FactorA"],
        "splitCount": 5,
        "groupIndex": 1,
    }

    settings = settings_module.resolve_group_strategy_settings(
        group,
        resolved_backtest_settings={"group-1": {}},
        fallback_group_settings={},
        page_uuid="page-1",
        data={},
        page_factors_dict={"FactorA": factor},
        selection_cache={},
    )

    assert resolved_ids == ["product-group:day"]
    assert settings["product_path_selection"] is selection


def test_resolve_group_strategy_settings_strips_implicit_auto_cost_basis_default(monkeypatch):
    p1 = _product()
    selection = _FakeSelection("sel-1", [p1])
    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products.selection_for_product_path_selection",
        lambda data, selection_id, *, page_uuid: selection,
    )
    factor = _FakeFactor(pd.DataFrame({p1: [1.0]}))
    g = {
        "id": "group-1",
        "product_path_selection_id": "sel-1",
        "factor_candidate_refs": ["FactorA"],
        "splitCount": 5,
        "groupIndex": 1,
    }

    settings = settings_module.resolve_group_strategy_settings(
        g,
        resolved_backtest_settings={
            "group-1": {
                "engine_mode": "auto",
                "cost_basis_method": "WeightAverage",
                "daily_mark_to_market_enabled": False,
            }
        },
        fallback_group_settings={},
        page_uuid="page-1",
        data={},
        page_factors_dict={"FactorA": factor},
        selection_cache={},
    )

    assert "cost_basis_method" not in settings
    assert "daily_mark_to_market_enabled" not in settings


def test_resolve_group_strategy_settings_keeps_explicit_cost_basis_default(monkeypatch):
    p1 = _product()
    selection = _FakeSelection("sel-1", [p1])
    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products.selection_for_product_path_selection",
        lambda data, selection_id, *, page_uuid: selection,
    )
    factor = _FakeFactor(pd.DataFrame({p1: [1.0]}))
    g = {
        "id": "group-1",
        "product_path_selection_id": "sel-1",
        "factor_candidate_refs": ["FactorA"],
        "splitCount": 5,
        "groupIndex": 1,
        "cost_basis_method": "WeightAverage",
    }

    settings = settings_module.resolve_group_strategy_settings(
        g,
        resolved_backtest_settings={
            "group-1": {
                "engine_mode": "auto",
                "cost_basis_method": "WeightAverage",
            }
        },
        fallback_group_settings={},
        page_uuid="page-1",
        data={},
        page_factors_dict={"FactorA": factor},
        selection_cache={},
    )

    assert settings["cost_basis_method"] == "WeightAverage"


def test_resolve_group_strategy_settings_reuses_cached_selection(monkeypatch):
    p1 = _product()
    selection = _FakeSelection("sel-shared", [p1])
    calls = []

    def _fake_resolve(data, selection_id, *, page_uuid):
        calls.append(selection_id)
        return selection

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products.selection_for_product_path_selection",
        _fake_resolve,
    )
    page_factors_dict = {"FactorA": _FakeFactor(pd.DataFrame({p1: [1.0]}))}
    selection_cache: dict = {}

    for group_id in ("group-1", "group-2"):
        g = {
            "id": group_id, "product_path_selection_id": "sel-shared",
            "factor_candidate_refs": ["FactorA"], "splitCount": 2, "groupIndex": 1,
        }
        settings_module.resolve_group_strategy_settings(
            g, resolved_backtest_settings={}, fallback_group_settings={},
            page_uuid="page-1", data={}, page_factors_dict=page_factors_dict,
            selection_cache=selection_cache,
        )

    assert calls == ["sel-shared"]  # only resolved once, second group reused the cache


def test_resolve_group_strategy_settings_keeps_full_factor_pool_and_passes_product_mask(monkeypatch):
    p1, p2, p3 = _product(), _product(), _product()
    selection = _FakeSelection("sel-1", [p1, p2, p3])
    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products.selection_for_product_path_selection",
        lambda data, selection_id, *, page_uuid: selection,
    )
    factor = _FakeFactor(pd.DataFrame({p1: [1.0], p2: [2.0], p3: [3.0]}))
    g = {
        "id": "group-1",
        "product_path_selection_id": "sel-1",
        "factor_candidate_refs": ["FactorA"],
        "splitCount": 2,
        "groupIndex": 1,
        "productMask": {p2.name: True, p3.name: True},
    }

    settings = settings_module.resolve_group_strategy_settings(
        g, resolved_backtest_settings={}, fallback_group_settings={},
        page_uuid="page-1", data={}, page_factors_dict={"FactorA": factor},
        selection_cache={},
    )

    assert settings["product_path_selection"] is selection
    assert settings["product_mask_names"] == (p2.name, p3.name)
    assert settings["factor"] is factor


def test_resolve_group_strategy_settings_missing_factor_raises(monkeypatch):
    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products.selection_for_product_path_selection",
        lambda data, selection_id, *, page_uuid: _FakeSelection(selection_id, []),
    )
    g = {
        "id": "group-1", "product_path_selection_id": "sel-1",
        "factor_candidate_refs": ["Missing"], "splitCount": 2, "groupIndex": 1,
    }
    with pytest.raises(ValueError, match="未找到因子"):
        settings_module.resolve_group_strategy_settings(
            g, resolved_backtest_settings={}, fallback_group_settings={},
            page_uuid="page-1", data={}, page_factors_dict={}, selection_cache={},
        )


def test_build_group_owner_rows_shape():
    groups = [
        {"id": "g1", "name": "batch:1/g1", "groupIndex": 1,
         "product_path_selection_id": "sel-1", "factor_candidate_refs": ["FactorA"]},
        {"id": "g2", "name": "G2", "groupIndex": 3,
         "product_path_selection_id": "sel-1", "factor_candidate_refs": ["FactorA"]},
    ]
    rows = settings_module.build_group_owner_rows(groups, is_ls=False)
    assert rows == [
        {"strategy_id": "g1", "display_name": "batch:1/g1",
         "group_id": "g1", "group_name": "batch:1/g1", "group_index": 0,
         "product_path_selection_id": "sel-1", "factor_ref": "FactorA", "is_ls": False},
        {"strategy_id": "g2", "display_name": "G2",
         "group_id": "g2", "group_name": "G2", "group_index": 2,
         "product_path_selection_id": "sel-1", "factor_ref": "FactorA", "is_ls": False},
    ]


def test_serialize_event_execution_accepts_orderflow_trace_list():
    execution = {
        "group_owner": [
            {
                "group_id": "g1",
                "group_name": "A1",
                "group_index": 0,
                "product_path_selection_id": "sel-1",
                "factor_alias": "FactorA",
                "is_ls": False,
            },
        ],
        "engine_result": {
            "engine": "native",
            "portfolios": {
                "g1": {
                    "equity_curve": {
                        "2026-01-01T09:01:00+08:00": 100.0,
                        "2026-01-01T09:02:00+08:00": 101.0,
                    },
                    "position_curve": {},
                    "execution_trace": [
                        {
                            "timestamp": "2026-01-01T09:02:00+08:00",
                            "order_id": "o2",
                            "step": "finalize_order",
                            "details": {"status": "filled"},
                        },
                        {
                            "timestamp": "2026-01-01T09:01:00+08:00",
                            "order_id": "o1",
                            "step": "construct_order",
                            "details": {"quantity": 1.0},
                        },
                    ],
                },
            },
            "target_trace": {"g1": {}},
            "strategy_diagnostics": {},
        },
    }

    serialized = serialize_event_execution(
        execution,
        settings_by_group={
            "g1": {
                "allocation_policy": "equal_notional",
                "rebalance_trigger": "on_factor_signal",
                "position_policy": "rebalance_to_target",
            },
        },
        evaluation_split=None,
    )

    strategy = serialized["engine_result"]["comparison"]["strategies"][0]
    assert strategy["execution_trace_points"] == 2
    assert strategy["execution_trace_checksum"]
    assert set(serialized["metrics"]) == {"A1"}
    assert serialized["groups"][0]["strategy_id"] == "g1"
    assert serialized["groups"][0]["display_name"] == "A1"
    assert serialized["groups"][0]["metrics_key"] == "A1"
    assert "key" not in serialized["groups"][0]
    assert "name" not in serialized["groups"][0]

    segmented = serialize_event_execution(
        execution,
        settings_by_group={
            "g1": {
                "allocation_policy": "equal_notional",
                "rebalance_trigger": "on_factor_signal",
                "position_policy": "rebalance_to_target",
                "evaluation_split": "2026-01-01T09:01:00+08:00",
            },
        },
        evaluation_split=None,
    )
    assert serialized["metrics_by_segment"] == {}
    assert set(segmented["metrics_by_segment"]["A1"]) == {
        "in_sample", "out_of_sample", "full",
    }
    assert segmented["metrics_by_segment"]["A1"]["full"] == segmented["metrics"]["A1"]


def test_serialize_event_execution_reports_event_notional_turnover():
    execution = {
        "group_owner": [{
            "group_id": "g1", "group_name": "A1", "group_index": 0,
            "product_path_selection_id": "sel-1", "factor_alias": "FactorA",
            "is_ls": False,
        }],
        "engine_result": {
            "engine": "native",
            "portfolios": {"g1": {
                "equity_curve": {
                    "2026-01-01T09:01:00+08:00": 100.0,
                    "2026-01-01T09:02:00+08:00": 100.0,
                },
                "display_equity_curve": {
                    "2026-01-01T09:01:00+08:00": 100.0,
                    "2026-01-01T09:02:00+08:00": 100.0,
                },
                "notional_curve": {
                    "2026-01-01T09:01:00+08:00": {"A": 0.0},
                    "2026-01-01T09:02:00+08:00": {"A": 200.0},
                },
                "position_curve": {
                    "2026-01-01T09:01:00+08:00": {"A": 0.0},
                    "2026-01-01T09:02:00+08:00": {"A": 1.0},
                },
            }},
            "target_trace": {"g1": {}}, "strategy_diagnostics": {},
        },
    }
    serialized = serialize_event_execution(
        execution,
        settings_by_group={"g1": {
            "allocation_policy": "equal_notional",
            "rebalance_trigger": "on_factor_signal",
            "position_policy": "rebalance_to_target",
        }},
        evaluation_split=None,
    )
    assert serialized["metrics"]["A1"]["Avg Turnover"] == 1.0
    assert serialized["groups"][0]["turnover_source"] == "event_notional_curve"
    assert "not fill-only" in serialized["groups"][0]["turnover_semantics"]


def test_serialize_event_execution_prefers_fill_audit_turnover():
    execution = {
        "group_owner": [{
            "group_id": "g1", "group_name": "A1", "group_index": 0,
            "product_path_selection_id": "sel-1", "factor_alias": "FactorA",
            "is_ls": False,
        }],
        "engine_result": {
            "engine": "native",
            "portfolios": {"g1": {
                "equity_curve": {
                    "2026-01-01T09:01:00+08:00": 100.0,
                    "2026-01-01T09:02:00+08:00": 100.0,
                },
                "fill_turnover": {
                    "average": 0.25, "observations": 1, "source": "fill_audit",
                },
                "notional_curve": {
                    "2026-01-01T09:01:00+08:00": {"A": 0.0},
                    "2026-01-01T09:02:00+08:00": {"A": 900.0},
                },
            }},
            "target_trace": {"g1": {}}, "strategy_diagnostics": {},
        },
    }
    serialized = serialize_event_execution(
        execution,
        settings_by_group={"g1": {
            "allocation_policy": "equal_notional",
            "rebalance_trigger": "on_factor_signal",
            "position_policy": "rebalance_to_target",
        }},
        evaluation_split=None,
    )
    assert serialized["metrics"]["A1"]["Avg Turnover"] == 0.25
    assert serialized["groups"][0]["turnover_source"] == "fill_audit"
    assert "fill_notional_over_equity" in serialized["groups"][0]["turnover_semantics"]


def test_serialize_event_execution_can_omit_summary_trace_checksum():
    execution = {
        "group_owner": [{
            "group_id": "g1", "group_name": "A1", "group_index": 0,
            "product_path_selection_id": "sel-1", "factor_alias": "FactorA",
            "is_ls": False,
        }],
        "engine_result": {
            "engine": "native",
            "portfolios": {
                "g1": {
                    "equity_curve": {
                        "2026-01-01T09:01:00+08:00": 100.0,
                        "2026-01-01T09:02:00+08:00": 101.0,
                    },
                    "execution_trace": [{
                        "timestamp": "2026-01-01T09:02:00+08:00",
                        "order_id": "o1", "step": "fill",
                    }],
                },
            },
            "target_trace": {"g1": {}},
            "strategy_diagnostics": {},
        },
    }
    serialized = serialize_event_execution(
        execution,
        settings_by_group={"g1": {
            "allocation_policy": "equal_notional",
            "rebalance_trigger": "on_factor_signal",
            "position_policy": "rebalance_to_target",
        }},
        evaluation_split=None,
        include_execution_trace_checksums=False,
    )
    strategy = serialized["engine_result"]["comparison"]["strategies"][0]
    assert strategy["execution_trace_points"] == 1
    assert strategy["execution_trace_checksum"] is None


def test_serialize_event_execution_keeps_duplicate_display_metrics_distinct():
    owners = [
        {
            "group_id": group_id,
            "group_name": "A1",
            "group_index": 0,
            "product_path_selection_id": "sel-1",
            "factor_alias": factor_alias,
            "is_ls": False,
        }
        for group_id, factor_alias in (("factor-a-a1", "FactorA"), ("factor-b-a1", "FactorB"))
    ]
    portfolios = {
        "factor-a-a1": {
            "equity_curve": {
                "2026-01-01T09:01:00+08:00": 100.0,
                "2026-01-01T09:02:00+08:00": 101.0,
            },
        },
        "factor-b-a1": {
            "equity_curve": {
                "2026-01-01T09:01:00+08:00": 100.0,
                "2026-01-01T09:02:00+08:00": 99.0,
            },
        },
    }
    settings = {
        owner["group_id"]: {
            "allocation_policy": "equal_notional",
            "rebalance_trigger": "on_factor_signal",
            "position_policy": "rebalance_to_target",
        }
        for owner in owners
    }

    serialized = serialize_event_execution(
        {
            "group_owner": owners,
            "engine_result": {
                "engine": "native",
                "portfolios": portfolios,
                "target_trace": {},
                "strategy_diagnostics": {},
            },
        },
        settings_by_group=settings,
        evaluation_split=None,
    )

    assert set(serialized["metrics"]) == {"factor-a-a1", "factor-b-a1"}
    assert [group["metrics_key"] for group in serialized["groups"]] == [
        "factor-a-a1",
        "factor-b-a1",
    ]
    assert serialized["metrics"]["factor-a-a1"]["Total Return"] > 0
    assert serialized["metrics"]["factor-b-a1"]["Total Return"] < 0
    assert all(group["strategy_configuration_id"] for group in serialized["groups"])


def test_long_short_default_id_matches_settings_and_owner_rows():
    source_settings = {
        f"g{i}": {
            "strategy_id": f"g{i}",
            "factor": object(),
            "product_path_selection": object(),
            "strategy_intent_mode": "group",
            "strategy_kind": "group",
        }
        for i in range(7)
    }
    ls_config = {
        "name": "",
        "long_group_id": "g0",
        "short_group_id": "g6",
    }
    normalized = dict(ls_config)
    strategy_id = settings_module.long_short_strategy_id(normalized, 0)
    normalized["strategy_id"] = strategy_id
    normalized.setdefault("id", strategy_id)

    settings = settings_module.resolve_long_short_strategy_settings(
        normalized,
        resolved_backtest_settings={},
        source_settings_by_alias=source_settings,
        fallback_group_settings={
            "engine_mode": "auto",
            "cost_basis_method": "WeightAverage",
        },
    )
    assert "cost_basis_method" not in settings
    owner_rows = settings_module.build_long_short_owner_rows(
        [normalized],
        source_owner_by_id={
            "g0": {
                "group_id": "g0",
                "product_path_selection_id": "sel-1",
                "factor_alias": "FactorA",
            },
            "g6": {
                "group_id": "g6",
                "product_path_selection_id": "sel-1",
                "factor_alias": "FactorA",
            },
        },
    )

    assert strategy_id == "ls-0"
    assert settings["strategy_id"] == "ls-0"
    assert settings["strategy_intent_mode"] == "long_short"
    assert settings["strategy_kind"] == "long_short"
    assert settings["long_leg_strategy_ids"] == [{"strategy_id": "g0", "group_id": "g0", "weight": 1.0}]
    assert settings["short_leg_strategy_ids"] == [{"strategy_id": "g6", "group_id": "g6", "weight": 1.0}]
    assert owner_rows[0]["group_id"] == "ls-0"

def test_execution_settings_supplies_run_defaults_without_flat_frontend_values() -> None:
    from server.jobs.planning.grouped_research.settings import resolve_flat_backtest_settings

    resolved = resolve_flat_backtest_settings(
        {
            "execution": {"settings": {
                "start_date": "2026-01-01",
                "end_date": "2026-01-31",
                "start_time": "09:00",
                "end_time": "15:00",
                "time_precision": "exact",
                "timezone": "Asia/Shanghai",
            }},
        },
        [{"id": "group-1"}],
        [],
    )

    settings = resolved["group-1"]
    assert settings["start_date"] == "2026-01-01"
    assert settings["end_date"] == "2026-01-31"
    assert settings["start_time"] == "09:00"
    assert settings["end_time"] == "15:00"
    assert settings["initial_capital_major"] == 100_000_000.0
    assert settings["allocation_policy"] == "equal_notional"


def test_sparse_run_reports_silent_strategy_defaults_for_frontend_notice() -> None:
    from server.jobs.planning.grouped_research.settings import (
        resolve_flat_backtest_settings,
        silent_default_settings_for_run,
    )

    payload = {
        "execution": {"settings": {
            "start_date": "2026-01-01",
            "end_date": "2026-01-31",
        }},
    }
    groups = [{"id": "group-1"}]
    resolved = resolve_flat_backtest_settings(payload, groups, [])

    defaults = silent_default_settings_for_run(payload, groups, [], resolved)

    by_key = {item["setting_key"]: item for item in defaults}
    assert by_key["allocation_policy"]["value"] == "equal_notional"
    assert by_key["allocation_policy"]["value_label"] == "等名义敞口"
    assert "execution_timing" not in by_key
    assert "execution_price_basis" not in by_key


def test_explicit_group_allocation_is_not_reported_as_silent_default() -> None:
    from server.jobs.planning.grouped_research.settings import (
        resolve_flat_backtest_settings,
        silent_default_settings_for_run,
    )

    payload = {
        "execution": {"settings": {
            "start_date": "2026-01-01",
            "end_date": "2026-01-31",
        }},
    }
    groups = [{"id": "group-1", "allocation_policy": "equal_notional"}]
    resolved = resolve_flat_backtest_settings(payload, groups, [])

    defaults = silent_default_settings_for_run(payload, groups, [], resolved)

    assert "allocation_policy" not in {item["setting_key"] for item in defaults}


def test_execution_settings_dict_is_the_only_run_settings_source() -> None:
    from server.jobs.planning.grouped_research.settings import resolve_flat_backtest_settings

    resolved = resolve_flat_backtest_settings(
        {
            "execution": {"settings": {
                "allocation_policy": "equal_notional",
                "initial_capital_major": 12_345_678,
                "start_date": "2025-01-01",
                "end_date": "2025-01-31",
            }},
        },
        [{"id": "group-1"}],
        [],
    )

    settings = resolved["group-1"]
    assert settings["allocation_policy"] == "equal_notional"
    assert settings["initial_capital_major"] == 12_345_678


def test_new_run_payload_rejects_top_level_registered_settings() -> None:
    from server.jobs.planning.grouped_research.settings import resolve_flat_backtest_settings

    with pytest.raises(ValueError, match="registered settings must be nested"):
        resolve_flat_backtest_settings(
            {
                "execution": {"settings": {
                    "allocation_policy": "equal_notional",
                    "start_date": "2025-01-01",
                    "end_date": "2025-01-31",
                }},
                "allocation_policy": "inverse_volatility",
            },
            [{"id": "group-1"}],
            [],
        )


def test_runtime_execution_projection_reads_nested_execution_settings() -> None:
    from server.jobs.planning.grouped_research.settings import resolve_flat_backtest_settings

    execution_settings = {
        "allocation_policy": "equal_notional",
        "initial_capital_major": 12_345_678,
        "start_date": "2025-01-01",
        "end_date": "2025-01-31",
    }
    resolved = resolve_flat_backtest_settings(
        {
            "run_spec": {
                "configuration": {
                    "analyses": {"backtest": {"execution": {"settings": execution_settings}}},
                },
            },
            "execution": {"settings": execution_settings},
            **execution_settings,
        },
        [{"id": "group-1"}],
        [],
    )

    assert resolved["group-1"]["allocation_policy"] == "equal_notional"
    assert resolved["group-1"]["initial_capital_major"] == 12_345_678


def test_conflicting_runtime_execution_projection_is_rejected() -> None:
    from server.jobs.planning.grouped_research.settings import resolve_flat_backtest_settings

    with pytest.raises(ValueError, match="registered settings must be nested"):
        resolve_flat_backtest_settings(
            {
                "run_spec": {"configuration": {}},
                "execution": {"settings": {
                    "allocation_policy": "equal_notional",
                    "start_date": "2025-01-01",
                    "end_date": "2025-01-31",
                }},
                "allocation_policy": "inverse_volatility",
            },
            [{"id": "group-1"}],
            [],
        )


def test_runtime_datetime_reads_time_values_from_execution_settings() -> None:
    from server.jobs.planning.grouped_research.settings import runtime_datetimes

    start_dt, end_dt = runtime_datetimes({
        "execution": {"settings": {
            "start_date": "2025-02-03",
            "end_date": "2025-02-28",
            "start_time": "10:15",
            "end_time": "14:45",
            "time_precision": "exact",
            "timezone": "Asia/Shanghai",
        }},
    })

    assert start_dt.is_set
    assert end_dt.is_set
    assert start_dt.ts.strftime("%Y-%m-%d %H:%M") == "2025-02-03 10:15"
    assert end_dt.ts.strftime("%Y-%m-%d %H:%M") == "2025-02-28 14:45"


def test_local_time_window_takes_precedence_over_group_envelope() -> None:
    from server.jobs.planning.grouped_research.settings import resolve_run_datetimes

    start_dt, end_dt = resolve_run_datetimes(
        {
            "start_date": "2025-02-01",
            "end_date": "2025-02-28",
            "time_precision": "trading_day",
        },
        {
            "group-1": {
                "start_date": "2025-01-01",
                "end_date": "2025-03-31",
                "time_precision": "trading_day",
            },
        },
    )

    assert start_dt.ts.strftime("%Y-%m-%d") == "2025-02-01"
    assert end_dt.ts.strftime("%Y-%m-%d") == "2025-02-28"


def test_group_time_windows_do_not_form_run_envelope_without_local_time_window() -> None:
    from server.jobs.planning.grouped_research.settings import resolve_run_datetimes

    with pytest.raises(ValueError, match="运行时间范围缺失: start_date, end_date"):
        resolve_run_datetimes(
            {},
            {
                "group-1": {
                    "start_date": "2025-01-15",
                    "end_date": "2025-02-15",
                    "time_precision": "trading_day",
                },
                "group-2": {
                    "start_date": "2025-01-01",
                    "end_date": "2025-01-31",
                    "time_precision": "trading_day",
                },
            },
        )


def test_execution_settings_builds_explicit_start_and_end_datetimes() -> None:
    from server.jobs.planning.grouped_research.settings import runtime_datetimes

    start_dt, end_dt = runtime_datetimes({
        "execution": {"settings": {
            "start_date": "2026-01-01",
            "end_date": "2026-01-31",
            "start_time": "09:00",
            "end_time": "15:00",
            "time_precision": "exact",
            "timezone": "Asia/Shanghai",
        }},
    })

    assert start_dt.is_set
    assert end_dt.is_set
    assert start_dt.ts.strftime("%Y-%m-%d %H:%M") == "2026-01-01 09:00"
    assert end_dt.ts.strftime("%Y-%m-%d %H:%M") == "2026-01-31 15:00"


def test_execution_settings_builds_trading_day_datetimes_without_time_or_timezone() -> None:
    from server.jobs.planning.grouped_research.settings import (
        resolve_flat_backtest_settings,
        runtime_datetimes,
    )

    payload = {
        "execution": {"settings": {
            "start_date": "2025-04-01",
            "end_date": "2025-04-30",
            "start_time": "11:23",
            "end_time": "14:56",
            "time_precision": "trading_day",
            "timezone": "Asia/Shanghai",
        }},
    }
    start_dt, end_dt = runtime_datetimes(payload)
    resolved = resolve_flat_backtest_settings(payload, [{"id": "group-1"}], [])

    assert start_dt.precision == "trading_day"
    assert end_dt.precision == "trading_day"
    assert start_dt.tz is None
    assert end_dt.tz is None
    assert start_dt.ts.strftime("%Y-%m-%d %H:%M") == "2025-04-01 00:00"
    assert end_dt.ts.strftime("%Y-%m-%d %H:%M") == "2025-04-30 00:00"
    assert resolved["group-1"]["time_precision"] == "trading_day"


def test_legacy_day_precision_is_rejected() -> None:
    from server.jobs.planning.grouped_research.settings import resolve_flat_backtest_settings

    with pytest.raises(ValueError, match="invalid value for time_precision"):
        resolve_flat_backtest_settings(
            {
                "execution": {"settings": {
                    "start_date": "2025-04-01",
                    "end_date": "2025-04-30",
                    "time_precision": "day",
                }},
            },
            [{"id": "group-1"}],
            [],
        )


def test_execution_settings_reports_missing_dates_before_dataindex_slice() -> None:
    from server.jobs.planning.grouped_research.settings import runtime_datetimes

    with pytest.raises(ValueError, match="运行时间范围缺失: start_date, end_date"):
        runtime_datetimes({
            "execution": {"settings": {
                "time_precision": "exact",
                "timezone": "Asia/Shanghai",
            }},
        })


def test_group_run_resolves_window_from_payload_execution_settings() -> None:
    """resolve_run_datetimes (called directly by run_group_test_stream's
    flattened pipeline, before groups/ls_configs are resolved) must read the
    run window from payload execution settings, not from any page-runtime-owned
    default -- the same contract the deleted per-selection FactorTester loop
    used to exercise indirectly via create_factor_tester_for_product_path_
    selection's start_dt/end_dt arguments."""
    from server.jobs.planning.grouped_research import settings as group_settings

    start_dt, end_dt = group_settings.resolve_run_datetimes(
        {
            "start_date": "2026-01-01",
            "end_date": "2026-01-31",
            "start_time": "09:00",
            "end_time": "15:00",
            "time_precision": "exact",
            "timezone": "Asia/Shanghai",
        },
        {},
    )

    assert start_dt.ts.strftime("%Y-%m-%d %H:%M") == "2026-01-01 09:00"
    assert end_dt.ts.strftime("%Y-%m-%d %H:%M") == "2026-01-31 15:00"
