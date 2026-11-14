"""TradeResearch contracts around the Alpha Rust factor runtime."""

import pandas as pd


def test_traderesearch_exports_alpha_factor_expr_without_legacy_module():
    import importlib.util

    from alpha.factor import FactorExpr as AlphaFactorExpr

    from tools import factors as public_factors

    assert public_factors.FactorExpr is AlphaFactorExpr
    assert importlib.util.find_spec("tools.factors.expr") is None


def test_sessions_from_trading_calendar_window():
    from alpha.factor import sessions_from_calendar

    from server.services.nautilus_bridge.session_calendar import (
        TradingCalendarWindow,
    )
    from server.services.nautilus_bridge.session_calendar import (
        TradingSession as ToolsSession,
    )

    calendar = TradingCalendarWindow(
        (
            ToolsSession("2026-01-05", 100, 200, 2),
            ToolsSession("2026-01-06", 300, 400, 2),
        )
    )
    scope = sessions_from_calendar(calendar)
    assert [(item.start_ns, item.end_ns) for item in scope.sessions] == [
        (100, 200),
        (300, 400),
    ]


def test_tools_incremental_uses_rust_facade_for_simple_rolling():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factor
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef

    expression = ToolColumnRef(DataColumn.CLOSE).rolling(2).mean()
    executor = compile_incremental_factor("mean", expression, ("A",))
    assert getattr(executor._multi, "uses_rust", False) is True
    executor.on_bar(
        pd.Timestamp("2026-01-05 09:30"), {"A": {DataColumn.CLOSE.name: 1.0}}
    )
    executor.on_bar(
        pd.Timestamp("2026-01-05 09:31"), {"A": {DataColumn.CLOSE.name: 3.0}}
    )
    assert executor.on_signal(pd.Timestamp("2026-01-05 09:31")) == {"A": 2.0}


def test_tools_fixed_rolling_nodes_use_alpha_contract_and_serializer():
    from alpha.factor import RollingOp as AlphaRollingOp
    from alpha.factor.compiler.spec import to_plan_spec

    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef

    expression = ToolColumnRef(DataColumn.CLOSE).rolling(3).mean()
    spec = to_plan_spec([expression], products=("A",))

    assert isinstance(expression, AlphaRollingOp)
    assert spec is not None
    assert spec["nodes"][-1] == {
        "kind": "rolling",
        "child": 0,
        "window": 3,
        "op": "mean",
        "min_periods": 3,
        "propagate_nan": True,
    }


def test_tools_cross_section_nodes_use_alpha_contract_and_group_serializer():
    from alpha.factor import CrossSectionalExpr as AlphaCrossSectionalExpr
    from alpha.factor.compiler.spec import to_plan_spec

    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef
    from tools.products.categories.Category import Category

    category = Category.from_members(
        alias="AlphaGroupContract",
        type=str,
        labels={"first": ["A"], "second": ["B"]},
    )
    expression = ToolColumnRef(DataColumn.CLOSE).cs_group_rank(category)
    spec = to_plan_spec([expression], products=("A", "B"))

    assert isinstance(expression, AlphaCrossSectionalExpr)
    assert spec is not None
    node = spec["nodes"][-1]
    assert node["kind"] == "cross"
    assert node["op"] == "rank"
    assert len(node["groups"]) == len(category.categories)


def test_tools_incremental_rust_facade_supports_multiple_columns():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factor
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef

    expression = ToolColumnRef(DataColumn.CLOSE) + ToolColumnRef(DataColumn.VOLUME)
    executor = compile_incremental_factor("sum", expression, ("A",))
    assert getattr(executor._multi, "uses_rust", False) is True
    executor.on_bar(
        pd.Timestamp("2026-01-05 09:30"),
        {"A": {DataColumn.CLOSE.name: 2.0, DataColumn.VOLUME.name: 3.0}},
    )
    assert executor.on_signal(pd.Timestamp("2026-01-05 09:30")) == {"A": 5.0}


def test_tools_linreg_uses_single_pass_rust_state():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factor
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef

    expression = ToolColumnRef(DataColumn.CLOSE).rolling(3).linreg_slope()
    executor = compile_incremental_factor("slope", expression, ("A",))
    assert getattr(executor._multi, "uses_rust", False) is True
    for timestamp, value in zip(
        pd.date_range("2026-01-05 09:30", periods=4, freq="min"),
        (1.0, 2.0, 3.0, 4.0),
    ):
        executor.on_bar(timestamp, {"A": {DataColumn.CLOSE.name: value}})
    assert executor.on_signal(pd.Timestamp("2026-01-05 09:33"))["A"] == 1.0


def test_tools_incremental_facade_uses_global_cse():
    from tools.data.types import DataColumn
    from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factors
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef

    close = ToolColumnRef(DataColumn.CLOSE)
    expression = close.rolling(2).mean()
    executor = compile_incremental_factors({"a": expression, "b": expression}, ("A",))
    assert executor.node_count == 2


def test_tools_window_bars_compiles_to_rust():
    from tools.data.types import DataColumn, DataFreq
    from tools.factors import window_bars
    from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factor
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef

    expression = ToolColumnRef(DataColumn.CLOSE).rolling(window_bars(5)).mean()
    executor = compile_incremental_factor(
        "m", expression, ("A",), source_freq=DataFreq.MIN1
    )
    assert getattr(executor._multi, "uses_rust", False) is True


def test_window_bars_250d_compiles_to_rust_session_window():
    from tools.data.types import DataColumn, DataFreq
    from tools.factors import window_bars
    from server.services.nautilus_bridge.session_calendar import (
        TradingCalendarWindow,
    )
    from server.services.nautilus_bridge.session_calendar import (
        TradingSession as ToolsSession,
    )
    from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factor
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef

    calendar = TradingCalendarWindow(
        (
            ToolsSession("2026-01-05", 0, 10, 2),
            ToolsSession("2026-01-06", 20, 30, 2),
        )
    )
    expression = ToolColumnRef(DataColumn.CLOSE).rolling(window_bars("250d")).mean()
    executor = compile_incremental_factor(
        "m",
        expression,
        ("A",),
        source_freq=DataFreq.MIN1,
        session_calendar=calendar,
    )
    assert getattr(executor._multi, "uses_rust", False) is True


def test_tools_bar_distance_compiles_to_rust_match_plan():
    from tools.data.types import DataColumn, DataFreq
    from tools.factors import CANDIDATE, CURRENT, bar_distance, scope_bars
    from tools.factors.adapters.alpha.execution.compiler import compile_incremental_factor
    from tools.factors.adapters.alpha.refs import ColumnRef as ToolColumnRef

    expression = bar_distance(
        ToolColumnRef(DataColumn.CLOSE),
        (CURRENT - CANDIDATE) > 1.5,
        scope=scope_bars(3),
        default=9.0,
    )
    executor = compile_incremental_factor(
        "d", expression, ("A",), source_freq=DataFreq.MIN1
    )
    assert getattr(executor._multi, "uses_rust", False) is True
    for timestamp, value in zip(
        pd.date_range("2026-01-05", periods=3, freq="min"), (10.0, 12.0, 9.0)
    ):
        executor.on_bar(timestamp, {"A": {DataColumn.CLOSE.name: value}})
    assert executor.on_signal(pd.Timestamp("2026-01-05 00:02"))["A"] == 9.0
