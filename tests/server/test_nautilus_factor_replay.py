"""Nautilus replay parity for Alpha-owned factor execution."""

from __future__ import annotations

import json

import pytest
from alpha.factor import (
    ColumnRef as AlphaColumnRef,
)
from alpha.factor import (
    ContinuousAdjustmentOperator,
    SignalAlign,
    adjust_column,
)
from alpha.factor import (
    term_spread as alpha_term_spread,
)

from server.services.nautilus_bridge.strategy_families import ThresholdState
from tests.nautilus_runtime import require_nautilus
from tests.server.strategy_replay_support import (
    run_strategy_family_replay,
)
from tests.server.strategy_replay_support import (
    sizing_execution_plan as _sizing_execution_plan,
)
from tests.nautilus_catalog_fixture import stage_real_contract_catalog
from tools.data.types import DataColumn

CLOSE_RAW = AlphaColumnRef(DataColumn.CLOSE)
OPEN_RAW = AlphaColumnRef(DataColumn.OPEN)
CLOSE = adjust_column(
    CLOSE_RAW,
    ContinuousAdjustmentOperator(),
    direction="forward",
    ratio_numerator=CLOSE_RAW,
    ratio_denominator=CLOSE_RAW,
)


def test_precomputed_and_incremental_modes_match_native_factor_and_trade_replay(tmp_path):
    """Precompute must finish the Rust factor series before the trading replay."""
    import csv

    require_nautilus()
    (tmp_path / "shared-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "shared-source", count=8)
    executions = {}
    traces = {}
    for mode in ("incremental", "precomputed"):
        execution_plan = _sizing_execution_plan(
            10_000_000, ("FactorFamily-000",), factor_mode=mode,
        )
        result = run_strategy_family_replay(
            inputs={"T": source},
            factor_bindings={"signal": CLOSE.rolling(3).semantics(min_periods=1).mean()},
            factor_refs={"signal": "factor:v2:" + "b" * 43},
            family=ThresholdState(entry=1, exit=0),
            output_dir=tmp_path / f"{mode}-reports",
            max_bars=8,
            batch_minutes=3,
            factor_mode=mode,
            trace_path=tmp_path / f"{mode}-factors.jsonl",
            execution_plan=execution_plan,
        )
        executions[mode] = result
        traces[mode] = (tmp_path / f"{mode}-factors.jsonl").read_text(encoding="utf-8")

    assert traces["precomputed"] == traces["incremental"]
    assert executions["precomputed"]["precomputed_factor_rows"] == 8
    assert executions["precomputed"]["factor_precompute_passes"] == 1
    assert executions["precomputed"]["trading_replay_passes"] == 1
    assert executions["incremental"]["factor_precompute_passes"] == 0
    assert executions["incremental"]["trading_replay_passes"] == 1
    assert executions["precomputed"]["orders"] == executions["incremental"]["orders"]
    assert executions["precomputed"]["orders"] > 0
    for mode in ("incremental", "precomputed"):
        with (tmp_path / f"{mode}-reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            rows = list(csv.DictReader(stream))
        executions[mode]["fills"] = [
            tuple(row[field] for field in ("instrument_id", "order_side", "last_qty", "last_px", "ts_event"))
            for row in rows
        ]
    assert executions["precomputed"]["fills"] == executions["incremental"]["fills"]


def test_frozen_daily_signal_schedule_has_exact_event_freshness_in_both_modes(tmp_path):
    """Calendar close events, values and trading actions agree across modes."""
    import csv
    from dataclasses import replace
    from types import SimpleNamespace

    require_nautilus()
    from server.services.nautilus_bridge.config import FrozenSignalSchedule
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input

    (tmp_path / "daily-schedule").mkdir()
    source = stage_real_contract_catalog(tmp_path / "daily-schedule", count=8)
    _folder, catalog, receipt, _instrument = _load_input(source)
    bars = catalog.query_bars(identifiers=[receipt["bar_type"]])
    times = [int(bar.ts_event) for bar in bars]
    calendar = SimpleNamespace(sessions=(
        SimpleNamespace(start_ns=times[0], end_ns=times[3]),
        SimpleNamespace(start_ns=times[4], end_ns=times[-1]),
    ))

    outcomes = {}
    for mode in ("incremental", "precomputed"):
        plan = replace(
            _sizing_execution_plan(10_000_000, ("FactorFamily-000",), factor_mode=mode),
            signal_schedule=FrozenSignalSchedule("1d", "last", "end"),
        )
        trace = tmp_path / f"daily-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source},
            factor_bindings={"signal": CLOSE},
            factor_refs={"signal": "factor:v2:" + "d" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"daily-{mode}-reports",
            max_bars=8, batch_minutes=3, execution_plan=plan,
            session_calendar=calendar, trace_path=trace, factor_mode=mode,
        )
        rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
        outcomes[mode] = {"result": result, "rows": rows}
        assert [row["freshness"][0] for row in rows] == [0, 0, 0, 1, 0, 0, 0, 1]
        assert result["strategy_publications"] == [8]
        assert result["factor_precompute_passes"] == (1 if mode == "precomputed" else 0)

    incremental = outcomes["incremental"]
    precomputed = outcomes["precomputed"]
    assert incremental["rows"] == precomputed["rows"]
    assert incremental["result"]["orders"] == precomputed["result"]["orders"]
    for mode in ("incremental", "precomputed"):
        with (tmp_path / f"daily-{mode}-reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            outcomes[mode]["fills"] = [
                tuple(row[field] for field in (
                    "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
                ))
                for row in csv.DictReader(stream)
            ]
    assert incremental["fills"] == precomputed["fills"]


@pytest.mark.parametrize("operation", ["corr", "cov"])
def test_alpha_vendor_factor_graph_matches_both_native_modes(
    tmp_path, operation,
):
    """Alpha-owned plans and the compatibility graph share one native contract."""
    require_nautilus()
    (tmp_path / "alpha-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "alpha-source", count=8)
    expression = getattr(
        CLOSE_RAW.rolling(3).semantics(min_periods=2), operation,
    )(OPEN_RAW)
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"{operation}-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + ("f" if operation == "corr" else "e") * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"{operation}-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    assert outcomes["incremental"][1] == outcomes["precomputed"][1]
    assert outcomes["incremental"][0]["python_factor_bar_callbacks"] == 0
    assert outcomes["precomputed"][0]["python_factor_bar_callbacks"] == 0
    assert outcomes["incremental"][0]["factor_precompute_passes"] == 0
    assert outcomes["precomputed"][0]["factor_precompute_passes"] == 1
    assert outcomes["precomputed"][0]["precomputed_factor_rows"] == 8


def test_alpha_vendor_adjustment_matches_compatibility_operator_in_both_modes(tmp_path):
    """Alpha's explicit adjustment inputs reach both native execution modes."""
    require_nautilus()

    (tmp_path / "alpha-adjustment-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "alpha-adjustment-source", count=8)
    alpha_expression = adjust_column(
        CLOSE_RAW, ContinuousAdjustmentOperator(), direction="forward",
        ratio_numerator=CLOSE_RAW, ratio_denominator=CLOSE_RAW,
    )
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"adjustment-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": alpha_expression},
            factor_refs={"signal": "factor:v2:" + "a" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"adjustment-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    assert outcomes["incremental"][1] == outcomes["precomputed"][1]
    assert outcomes["precomputed"][0]["factor_precompute_passes"] == 1
    assert outcomes["precomputed"][0]["precomputed_factor_rows"] == 8


@pytest.mark.parametrize("unlisted_file", [False, True])
def test_term_curve_custom_data_matches_precomputed_and_incremental_native_replay(tmp_path, unlisted_file):
    """Source snapshots reach Alpha's plan in both native replay modes."""
    import csv

    require_nautilus()
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input
    from server.services.nautilus_bridge.term_curve_data import (
        make_term_curve_snapshot,
        write_term_curve_catalog,
    )
    from traderesearch_data.nautilus import TermCurveCatalogRef

    (tmp_path / "term-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "term-source", count=8)
    first_available = int(_load_input(source)[2]["first_available_ns"])
    snapshot_time = first_available - 1
    initial_curve = make_term_curve_snapshot(
        product_ref="T", column="CLOSE",
        days_to_maturity=[30.0, 90.0], values=[103.0, 101.0],
        ts_event=snapshot_time, ts_init=snapshot_time,
    )
    refreshed_at = first_available + 2 * 60_000_000_000 + 1
    refreshed_curve = make_term_curve_snapshot(
        product_ref="T", column="CLOSE",
        days_to_maturity=[30.0, 90.0], values=[105.0, 101.0],
        ts_event=refreshed_at - 1, ts_init=refreshed_at,
    )
    curve_receipt = write_term_curve_catalog(
        (initial_curve, refreshed_curve), tmp_path / "source-term-curves",
    )
    curve_ref = TermCurveCatalogRef(
        authority="source-installation", bundle_id="source-bundle",
        bundle_version="1", bundle_fingerprint="sha256:" + "a" * 64,
        signal_member_id="signals", member_id="curves",
        source_product_ref="T", product_ref="T", installation_ref="",
        manager_id="", node_id="", source_revision="sha256:" + "b" * 64,
        catalog_dir=curve_receipt["root"], columns=("CLOSE",),
        catalog_files=tuple((
            str(item["path"]), str(item["type_name"]),
            int(item["bytes"]), str(item["sha256"]),
        ) for item in curve_receipt["receipt"]["catalog_files"]),
        count=int(curve_receipt["count"]),
        first_available_ns=int(curve_receipt["first_available_ns"]),
        last_available_ns=int(curve_receipt["last_available_ns"]),
    )
    if unlisted_file:
        from shutil import copyfile

        original = curve_ref.catalog_dir / curve_ref.catalog_files[0][0]
        copyfile(original, original.with_name("unlisted.parquet"))

    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace_path = tmp_path / f"term-{mode}.jsonl"
        options = dict(
            inputs={"T": source},
            factor_bindings={"signal": alpha_term_spread(near_rank=0, far_rank=1)},
            factor_refs={"signal": "factor:v2:" + "d" * 43},
            family=ThresholdState(entry=1.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"term-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode,
            term_curve_catalogs=(curve_ref.replay_input(),), trace_path=trace_path,
            execution_plan=_sizing_execution_plan(
                10_000_000, ("FactorFamily-000",), factor_mode=mode,
            ),
        )
        if unlisted_file:
            with pytest.raises(ValueError, match="Parquet inventory differs"):
                run_strategy_family_replay(**options)
            assert not trace_path.exists()
            continue
        result = run_strategy_family_replay(**options)
        outcomes[mode] = {
            "result": result,
            "trace": trace_path.read_text(encoding="utf-8"),
        }
        with (tmp_path / f"term-{mode}-reports" / "fills.csv").open(
            newline="", encoding="utf-8",
        ) as stream:
            rows = list(csv.DictReader(stream))
        outcomes[mode]["fills"] = [
            tuple(row[field] for field in (
                "instrument_id", "order_side", "last_qty", "last_px", "ts_event",
            ))
            for row in rows
        ]

    if unlisted_file:
        return

    incremental = outcomes["incremental"]
    precomputed = outcomes["precomputed"]
    assert incremental["trace"] == precomputed["trace"]
    assert incremental["result"]["factor_mode"] == "incremental"
    assert precomputed["result"]["factor_mode"] == "precomputed"
    assert incremental["result"]["factor_precompute_passes"] == 0
    assert precomputed["result"]["factor_precompute_passes"] == 1
    assert precomputed["result"]["precomputed_factor_rows"] == 8
    assert incremental["result"]["orders"] == precomputed["result"]["orders"] > 0
    assert incremental["fills"] == precomputed["fills"]
    values = [
        value
        for row in map(json.loads, incremental["trace"].splitlines())
        for value in row.get("values", ())
    ]
    assert values == pytest.approx([2.0] * 3 + [4.0] * 5)


@pytest.mark.parametrize("operation", ["corr", "cov"])
def test_precomputed_bridge_replays_pair_rolling_factor_in_rust(tmp_path, operation):
    """Pair rolling factors use the same native plan in precompute and live replay."""
    require_nautilus()
    (tmp_path / "shared-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "shared-source", count=8)
    expression = getattr(
        CLOSE_RAW.rolling(3).semantics(min_periods=2), operation,
    )(OPEN_RAW)
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"{operation}-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={
                "signal": "factor:v2:" + ("e" if operation == "corr" else "f") * 43,
            },
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"{operation}-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    assert incremental[0]["factor_precompute_passes"] == 0
    assert precomputed[0]["factor_precompute_passes"] == 1
    assert precomputed[0]["precomputed_factor_rows"] == 8
    assert precomputed[0]["factor_precompute_replay"]["bars"] == 8
    assert all(item[0]["python_factor_bar_callbacks"] == 0 for item in outcomes.values())
    rows = [json.loads(line) for line in precomputed[1].splitlines()]
    assert len(rows) == 8
    assert all(len(row["values"]) == 1 for row in rows)


@pytest.mark.parametrize("operation", ["argmax", "linreg_r2"])
def test_precomputed_bridge_replays_single_rolling_factor_in_rust(tmp_path, operation):
    """Single-input extrema and regression share native precompute/live semantics."""
    require_nautilus()
    (tmp_path / "shared-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "shared-source", count=8)
    expression = getattr(CLOSE_RAW.rolling(3), operation)()
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"{operation}-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + "b" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"{operation}-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    assert incremental[0]["factor_precompute_passes"] == 0
    assert precomputed[0]["factor_precompute_passes"] == 1
    assert precomputed[0]["precomputed_factor_rows"] == 8
    assert precomputed[0]["factor_precompute_replay"]["bars"] == 8
    assert all(item[0]["python_factor_bar_callbacks"] == 0 for item in outcomes.values())


def test_precomputed_bridge_replays_alpha_session_scope_factor_in_rust(tmp_path):
    """Alpha's session scope has matching incremental and precomputed results."""
    from alpha.factor import TradingSession, scope_session

    require_nautilus()
    (tmp_path / "shared-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "shared-source", count=8)
    receipt = json.loads(
        (source.catalog_dir / "factor_tester_catalog_receipt.json").read_text(
            encoding="utf-8",
        ),
    )
    sessions = tuple(
        TradingSession(int(item["start_ns"]), int(item["end_ns"]), item["trading_day"])
        for item in receipt["session_summaries"]
    )
    expression = CLOSE_RAW.groupby_scope(scope_session(sessions)).mean()
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"session-linreg-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + "e" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"session-linreg-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode,
            trace_path=trace,
        )
        outcomes[mode] = (result, trace.read_text(encoding="utf-8"))

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    assert incremental[0]["python_factor_bar_callbacks"] == 0
    assert precomputed[0]["python_factor_bar_callbacks"] == 0
    assert incremental[0]["factor_precompute_passes"] == 0
    assert precomputed[0]["factor_precompute_passes"] == 1
    assert precomputed[0]["precomputed_factor_rows"] == 8


@pytest.mark.parametrize("basepoint", ["first", "last"])
@pytest.mark.parametrize("scope_anchor", ["start", "end"])
@pytest.mark.parametrize("include_current", [True, False])
@pytest.mark.parametrize("partial", ["drop", "emit"])
def test_precomputed_bridge_replays_alpha_daily_signal_align_in_rust(
    tmp_path, basepoint, scope_anchor, include_current, partial,
):
    """Daily SignalAlign close events agree in both native factor modes."""
    from alpha.factor import TradingSession, scope_trading_day

    from server.services.nautilus_bridge.replay.catalog_replay import _load_input

    require_nautilus()
    (tmp_path / "daily-signal-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "daily-signal-source", count=8)
    receipt = json.loads(
        (source.catalog_dir / "factor_tester_catalog_receipt.json").read_text(
            encoding="utf-8",
        ),
    )
    sessions = tuple(
        TradingSession(
            int(item["start_ns"]), int(item["end_ns"]), item["trading_day"],
        )
        for item in receipt["session_summaries"]
    )
    expression = SignalAlign(
        CLOSE_RAW, "1D", scope=scope_trading_day(sessions),
        basepoint=basepoint, scope_anchor=scope_anchor,
        include_current=include_current, partial=partial,
    )
    _folder, catalog, input_receipt, _instrument = _load_input(source)
    source_bars = catalog.query_bars(identifiers=[input_receipt["bar_type"]])
    session_end = int(input_receipt["session_summaries"][-1]["end_ns"])
    eligible = [
        bar for bar in source_bars
        if int(bar.ts_event) < session_end
        or include_current and int(bar.ts_event) == session_end
    ]
    expected_bar = eligible[0] if basepoint == "first" else eligible[-1]
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"daily-signal-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + "d" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"daily-signal-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode, trace_path=trace,
        )
        rows = [
            json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()
        ]
        outcomes[mode] = (result, rows)
        assert result["factor_actors"] == 1
        assert result["python_factor_bar_callbacks"] == 0
        assert result["factor_precompute_passes"] == (1 if mode == "precomputed" else 0)

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    # This catalog contains one short observed session; its daily close is the
    # last available bar, so no daily value can be published earlier.
    assert [row["freshness"][0] for row in incremental[1]] == [0, 0, 0, 0, 0, 0, 0, 1]
    assert all(row["values"][0] is None for row in incremental[1][:-1])
    assert incremental[1][-1]["values"][0] == pytest.approx(float(expected_bar.close))
    assert precomputed[0]["precomputed_factor_rows"] == 8


@pytest.mark.parametrize("basepoint", ["first", "last"])
@pytest.mark.parametrize("include_current", [True, False])
@pytest.mark.parametrize("partial", ["drop", "emit"])
def test_bridge_replays_clock_anchored_signal_causally_in_both_rust_modes(
    tmp_path, basepoint, include_current, partial,
):
    """A mid-session daily anchor cannot sample later Bars in either mode."""
    from types import SimpleNamespace

    import pandas as pd
    from alpha.factor import TradingSession, scope_trading_day

    from server.services.nautilus_bridge.replay.catalog_replay import _load_input

    require_nautilus()
    (tmp_path / "clock-signal-source").mkdir()
    source = stage_real_contract_catalog(tmp_path / "clock-signal-source", count=8)
    _folder, catalog, receipt, _instrument = _load_input(source)
    source_bars = catalog.query_bars(identifiers=[receipt["bar_type"]])
    anchor_index = 3
    anchor_bar = source_bars[anchor_index]
    anchor_clock = (
        pd.Timestamp(int(anchor_bar.ts_event), unit="ns", tz="UTC")
        .tz_convert("Asia/Shanghai")
        .strftime("%H:%M:%S")
    )
    sessions = tuple(
        TradingSession(
            int(item["start_ns"]), int(item["end_ns"]), item["trading_day"],
        )
        for item in receipt["session_summaries"]
    )
    calendar = SimpleNamespace(sessions=sessions, timezone="Asia/Shanghai")
    expression = SignalAlign(
        CLOSE_RAW, "1D", scope=scope_trading_day(sessions),
        basepoint=basepoint, scope_anchor=anchor_clock,
        include_current=include_current, partial=partial,
    )
    eligible = [
        bar for bar in source_bars
        if int(bar.ts_event) < int(anchor_bar.ts_event)
        or include_current and int(bar.ts_event) == int(anchor_bar.ts_event)
    ]
    expected_bar = eligible[0] if basepoint == "first" else eligible[-1]
    outcomes = {}
    for mode in ("incremental", "precomputed"):
        trace = tmp_path / f"clock-signal-{mode}.jsonl"
        result = run_strategy_family_replay(
            inputs={"T": source}, factor_bindings={"signal": expression},
            factor_refs={"signal": "factor:v2:" + "c" * 43},
            family=ThresholdState(entry=0.0, exit=0.0, side_mode="long_only"),
            output_dir=tmp_path / f"clock-signal-{mode}-reports",
            max_bars=8, batch_minutes=3, factor_mode=mode,
            session_calendar=calendar, trace_path=trace,
        )
        rows = [
            json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()
        ]
        outcomes[mode] = (result, rows)
        assert result["factor_actors"] == 1
        assert result["python_factor_bar_callbacks"] == 0
        assert result["factor_precompute_passes"] == (1 if mode == "precomputed" else 0)

    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[1] == precomputed[1]
    assert [row["timestamp_ns"] for row in incremental[1]] == [
        int(bar.ts_event) for bar in source_bars
    ]
    assert all(row["values"][0] is None for row in incremental[1][:anchor_index])
    assert incremental[1][anchor_index]["freshness"][0] == 1
    assert incremental[1][anchor_index]["values"][0] == pytest.approx(
        float(expected_bar.close),
    )
    final_row = incremental[1][-1]
    assert final_row["freshness"][0] == int(partial == "emit")
    if partial == "emit":
        partial_index = (
            anchor_index + 1 if basepoint == "first"
            else len(source_bars) - 1 if include_current
            else len(source_bars) - 2
        )
        assert final_row["values"][0] == pytest.approx(
            float(source_bars[partial_index].close),
        )
    else:
        assert final_row["values"][0] == pytest.approx(
            float(expected_bar.close),
        )
    assert precomputed[0]["precomputed_factor_rows"] == 8
