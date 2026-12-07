from __future__ import annotations

import json
import re
from dataclasses import asdict, replace
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from alpha.factor import (
    ColumnRef as AlphaColumnRef,
)
from alpha.factor import (
    ContinuousAdjustmentOperator,
    adjust_column,
)

from server.services.nautilus_bridge.replay.factor_planning import (
    _required_adjustment_data_columns,
    _required_adjustment_input_plans,
    _required_adjustment_operators,
    build_adjustment_ratio_overrides,
)
from server.services.nautilus_bridge.replay.factor_planning.adjustment_inputs import (
    _history_rows,
    _load_panel,
    _matches_signal_product,
    _roll_asof_day,
    _roll_input_days,
)
from tools.data.types import DataColumn, DataColumnRef

PRODUCT = "Product/Futures/ContinuousSeries/_products/T.CFE"
SERIES = PRODUCT + "::primary_raw"
SOURCE_PRODUCT = "Product/Futures/CNFutures/_products/T.CFE"
OLD = "CFFEX|F|T|2403"
NEW = "CFFEX|F|T|2406"
ROLL_NS = int(datetime(2024, 1, 4, 7, tzinfo=UTC).timestamp() * 1e9)


def test_night_roll_cannot_read_dates_beyond_the_event_even_across_a_weekend():
    effective_ns = int(datetime(2024, 1, 5, 13, tzinfo=UTC).timestamp() * 1e9)
    route = {"effective_at_ns": effective_ns, "trading_day": "2024-01-08"}
    assert _roll_asof_day(route) == date(2024, 1, 5)


@pytest.mark.parametrize("close_offset_ns", [-1, 0, 1])
def test_roll_ratio_uses_only_sessions_closed_by_the_exact_transition(close_offset_ns):
    event = int(datetime(2024, 1, 5, 13, tzinfo=UTC).timestamp()) * 1_000_000_000
    route = {
        "effective_at_ns": event, "trading_day": "2024-01-08",
        "pre_contract_uid": OLD, "contract_uid": NEW,
    }
    receipt = {
        "route_observations": [route],
        "session_summaries": [
            {"trading_day": "2024-01-05", "end_ns": event + close_offset_ns},
            {"trading_day": "2024-01-08", "end_ns": event + 3 * 86_400_000_000_000},
        ],
    }
    if close_offset_ns > 0:
        with pytest.raises(ValueError, match="has not closed"):
            _roll_input_days(receipt)
    else:
        assert _roll_input_days(receipt) == [(route, date(2024, 1, 5), True)]


def test_adjustment_history_uses_alpha_plan_warmup_for_daily_inputs():
    session_plan = {
        "nodes": [
            {"kind": "column", "index": 0},
            {
                "kind": "session_rolling", "child": 0,
                "lookback_sessions": 7, "sessions": [[0, 1, 1]],
                "op": "mean", "min_periods": 1,
            },
        ],
        "outputs": [1],
    }
    serial_plan = {
        "nodes": [
            {"kind": "column", "index": 0},
            {"kind": "shift", "child": 0, "periods": 2},
            {
                "kind": "rolling", "child": 1, "window": 20,
                "op": "mean", "min_periods": 1,
            },
        ],
        "outputs": [2],
    }

    assert _history_rows(session_plan) == 8
    assert _history_rows(serial_plan) == 22


def test_adjustment_history_rejects_unknown_alpha_output_node():
    with pytest.raises(ValueError, match="unknown output node"):
        _history_rows({"nodes": [{"kind": "column", "index": 0}], "outputs": [1]})


def test_adjustment_source_matching_keeps_continuous_series_variants_distinct():
    primary = SimpleNamespace(
        product_ref="signal-bundle/T.CFE/primary",
        series_ref=PRODUCT + "::primary_adjusted",
        source_product_ref=SOURCE_PRODUCT,
    )
    secondary = SimpleNamespace(
        product_ref="signal-bundle/T.CFE/secondary",
        series_ref=PRODUCT + "::secondary_adjusted",
        source_product_ref=SOURCE_PRODUCT,
    )
    primary_column = {
        "product_ref": PRODUCT,
        "series_ref": primary.series_ref,
    }
    secondary_column = {
        "product_ref": PRODUCT,
        "series_ref": secondary.series_ref,
    }
    shared_listed_product_column = {
        "product_ref": SOURCE_PRODUCT,
        "series_ref": None,
    }

    assert _matches_signal_product(primary_column, primary)
    assert not _matches_signal_product(primary_column, secondary)
    assert not _matches_signal_product(secondary_column, primary)
    assert _matches_signal_product(secondary_column, secondary)
    # An unqualified listed-contract source can intentionally feed both
    # continuous variants of the same source product.
    assert _matches_signal_product(shared_listed_product_column, primary)
    assert _matches_signal_product(shared_listed_product_column, secondary)


def _ref(*, bundle: str, node: str, install: str) -> DataColumnRef:
    return DataColumnRef(
        column_key="daily_vwap", factor_name_token="VW",
        value_type="float64", authority="manager-a", bundle_id=bundle,
        bundle_version="1", bundle_fingerprint="sha256:" + node[-1] * 64,
        member_id="daily", installation_ref=install, node_id=node,
        product_ref=PRODUCT, series_ref=SERIES,
        source_column="VWAP", native_column="VWAP",
        adjustment={
            "state": "raw", "method": "none", "direction": "none",
            "price_basis": "raw", "anchor": "none",
        },
    )


def _manager_reader_for(references, monkeypatch, *, missing_day_node=None):
    from server.manager.services import execution_adjustments
    from traderesearch_data.execution import BarOffer, BundleInstallation

    bindings = []
    node_rows = []
    by_endpoint = {}
    for index, reference in enumerate(references):
        installation = BundleInstallation(
            authority=reference.authority,
            node_id=reference.node_id,
            installation_id=f"installation-{index}",
            bundle_id=reference.bundle_id,
            bundle_version=reference.bundle_version,
            bundle_fingerprint=reference.bundle_fingerprint,
            owner="alice",
        )
        reference = replace(
            reference, installation_ref=installation.installation_ref,
        )
        offer = BarOffer(
            installation=installation, member_id=reference.member_id,
            product_ref=reference.product_ref, bar_spec="1-DAY-LAST-EXTERNAL",
            price_basis="raw", time_semantics="interval_end",
            fields=(reference.native_column.lower(),),
            coverage_start_ns=1, coverage_end_ns=2, available=True,
        )
        offer_data = asdict(offer)
        source_ref = offer.source_ref
        bindings.append({
            "column_ref": reference.manifest(),
            "source_ref": source_ref,
            "offer": offer_data,
        })
        endpoint = f"https://{reference.node_id}.internal"
        node_rows.append({
            "online": True,
            "capabilities": {
                "execution_target": {
                    "manager_id": reference.authority,
                    "node_id": reference.node_id,
                },
                "offers": [offer_data],
                "market_endpoint": endpoint,
            },
        })
        values = (
            {OLD: (90, 100), NEW: (45, 50)}
            if index == 0 else {OLD: (80, 90), NEW: (40, 50)}
        )
        by_endpoint[endpoint] = (reference.manifest(), source_ref, values)

    class Repository:
        def list_worker_targets(self):
            return node_rows

    calls = []

    class Client:
        def __init__(self, endpoint, **_):
            self.endpoint = endpoint

        def post_json(self, path, payload):
            assert path == "/api/execution/market/adjustment-inputs"
            reference, source_ref, values = by_endpoint[self.endpoint]
            assert payload["column_ref"] == reference
            calls.append((self.endpoint, reference, payload["start_date"], payload["end_date"]))
            missing_contract = OLD if self.endpoint == "https://node-a.internal" else NEW
            rows = [
                {"contract_uid": uid, "trading_day": day, "value": str(value)}
                for uid, prices in values.items()
                for day, value in zip(("2024-01-02", "2024-01-03"), prices)
                if not (
                    missing_day_node == self.endpoint
                    and day == "2024-01-03"
                    and uid == missing_contract
                )
            ]
            return {
                "column_ref": reference,
                "source_ref": source_ref,
                "node_id": self.endpoint.split("//", 1)[1].split(".", 1)[0],
                "contract_intervals": [
                    {"contract_uid": uid, "start_day": "2024-01-01", "end_day": None}
                    for uid in payload["contract_uids"]
                ],
                "rows": rows,
            }

    monkeypatch.setattr(execution_adjustments, "ServiceHTTPClient", Client)
    monkeypatch.setattr(
        execution_adjustments, "configured_client", lambda _name: object(),
    )
    record = SimpleNamespace(
        owner="alice",
        job_spec={"execution_binding": {"adjustment_inputs": bindings}},
    )
    state = SimpleNamespace(server_id="manager-a", job_repository=Repository())

    def reader(**request):
        return execution_adjustments.read_bound_adjustment_inputs(
            state, record=record, request=request,
        )

    return tuple(
        DataColumnRef.from_value(bindings[index]["column_ref"])
        for index, _reference in enumerate(references)
    ), reader, calls, bindings


@pytest.mark.parametrize("night_session", [False, True])
@pytest.mark.parametrize(("missing_side", "has_session"), [
    (None, True), ("node-a", True), ("node-b", True), ("node-b", False),
])
def test_roll_ratio_aggregates_two_bundle_nodes_and_evaluates_composite_in_alpha_rust(
    tmp_path: Path, monkeypatch, night_session, missing_side, has_session,
):
    numerator = _ref(bundle="BundleA", node="node-a", install="install-a")
    denominator = _ref(bundle="BundleB", node="node-b", install="install-b")
    (numerator, denominator), reader, calls, bound = _manager_reader_for(
        (numerator, denominator), monkeypatch,
        missing_day_node=f"https://{missing_side}.internal" if missing_side else None,
    )
    policy = ContinuousAdjustmentOperator()
    expression = adjust_column(
        AlphaColumnRef(DataColumn.CLOSE), policy,
        ratio_numerator=AlphaColumnRef(numerator) * 2,
        ratio_denominator=AlphaColumnRef(denominator),
    ).rolling(2).semantics(min_periods=1).mean()
    plans = _required_adjustment_input_plans(
        (expression,), products=(SERIES,), factor_mode="precomputed",
    )
    data_columns = _required_adjustment_data_columns(
        (expression,), adjustment_input_plans=plans,
    )
    operators = _required_adjustment_operators((expression,))
    assert len(plans) == 1 and plans[0]["role"] == "ratio_numerator"
    assert {json.dumps(item, sort_keys=True) for item in data_columns} == {
        json.dumps(numerator.manifest(), sort_keys=True),
        json.dumps(denominator.manifest(), sort_keys=True),
    }

    effective_ns = (
        int(datetime(2024, 1, 3, 13, tzinfo=UTC).timestamp() * 1e9)
        if night_session else ROLL_NS
    )
    receipt_dir = tmp_path / "signal"
    receipt_dir.mkdir()
    (receipt_dir / "factor_tester_signal_catalog_receipt.json").write_text(
        json.dumps({
            "session_summaries": [{
                "trading_day": "2024-01-03",
                "end_ns": int(datetime(2024, 1, 3, 7, tzinfo=UTC).timestamp() * 1e9),
            }] if has_session else [],
            "route_observations": [{
                "pre_contract_uid": OLD, "contract_uid": NEW,
                "effective_at_ns": effective_ns,
                **({"trading_day": "2024-01-04"} if night_session else {}),
            }],
        }),
        encoding="utf-8",
    )
    signal = SimpleNamespace(
        product_ref=PRODUCT, series_ref=SERIES,
        source_product_ref=SOURCE_PRODUCT, catalog_dir=receipt_dir,
    )
    options = dict(
        signal_refs=(signal,), operators=operators, plans=plans,
        data_columns=data_columns, bound_inputs=bound, reader=reader,
    )

    if missing_side:
        missing_contract = OLD if missing_side == "node-a" else NEW
        error = (
            f"{re.escape(missing_contract)}/2024-01-03.*missing the frozen trading day"
            if has_session else "ratio inputs use different trading days"
        )
        with pytest.raises(ValueError, match=error):
            build_adjustment_ratio_overrides(**options)
        return
    overrides, metrics = build_adjustment_ratio_overrides(**options)
    selector = f"{operators[0]['ratio_numerator']}|{operators[0]['ratio_denominator']}"
    assert len(overrides[PRODUCT]) == 1  # inputs are frozen once per observed roll
    assert overrides[PRODUCT][(NEW, effective_ns, selector)] == ("200.0", "50")
    assert {item[0] for item in calls} == {
        "https://node-a.internal", "https://node-b.internal",
    }
    assert {item[2:] for item in calls} == {("2023-11-19", "2024-01-03")}
    assert metrics["source_rows"] == 8
    assert metrics["source_reader_calls"] == 2
    assert metrics["rust_plan_evaluations"] == 1
    assert metrics["source_bytes"] > 0


def test_shared_physical_adjustment_panels_are_loaded_once_for_series_variants(
    tmp_path: Path, monkeypatch,
):
    numerator = replace(
        _ref(bundle="BundleA", node="node-a", install="install-a"),
        product_ref=SOURCE_PRODUCT, series_ref=None,
    )
    denominator = replace(
        _ref(bundle="BundleB", node="node-b", install="install-b"),
        product_ref=SOURCE_PRODUCT, series_ref=None,
    )
    (numerator, denominator), reader, calls, bound = _manager_reader_for(
        (numerator, denominator), monkeypatch,
    )
    expression = adjust_column(
        AlphaColumnRef(DataColumn.CLOSE), ContinuousAdjustmentOperator(),
        ratio_numerator=AlphaColumnRef(numerator),
        ratio_denominator=AlphaColumnRef(denominator),
    )
    operators = _required_adjustment_operators((expression,))
    data_columns = _required_adjustment_data_columns((expression,))

    signals = []
    for variant in ("primary", "secondary"):
        receipt_dir = tmp_path / variant
        receipt_dir.mkdir()
        (receipt_dir / "factor_tester_signal_catalog_receipt.json").write_text(
            json.dumps({"route_observations": [{
                "pre_contract_uid": OLD, "contract_uid": NEW,
                "effective_at_ns": ROLL_NS,
            }]}),
            encoding="utf-8",
        )
        signals.append(SimpleNamespace(
            product_ref=f"signal-bundle/T.CFE/{variant}",
            series_ref=f"{PRODUCT}::{variant}_adjusted",
            source_product_ref=SOURCE_PRODUCT,
            catalog_dir=receipt_dir,
        ))

    overrides, metrics = build_adjustment_ratio_overrides(
        signal_refs=tuple(signals), operators=operators, plans=(),
        data_columns=data_columns, bound_inputs=bound, reader=reader,
    )

    selector = f"{operators[0]['ratio_numerator']}|{operators[0]['ratio_denominator']}"
    for signal in signals:
        assert overrides[signal.product_ref][(NEW, ROLL_NS, selector)] == ("100", "50")
    assert len(calls) == 2
    assert metrics["source_reader_calls"] == 2
    assert metrics["source_rows"] == 8


def test_frozen_runspec_passes_manager_ratio_inputs_to_native_precompute_replay(
    tmp_path: Path, monkeypatch,
):
    from server.services.nautilus_bridge.replay import run_spec as bridge
    from traderesearch_data.nautilus import CatalogSet, SignalCatalogRef

    numerator = _ref(bundle="BundleA", node="node-a", install="install-a")
    denominator = _ref(bundle="BundleB", node="node-b", install="install-b")
    (numerator, denominator), reader, calls, bound = _manager_reader_for(
        (numerator, denominator), monkeypatch,
    )
    expression = adjust_column(
        AlphaColumnRef(DataColumn.CLOSE), ContinuousAdjustmentOperator(),
        ratio_numerator=AlphaColumnRef(numerator) * 2,
        ratio_denominator=AlphaColumnRef(denominator),
    ).rolling(2).semantics(min_periods=1).mean()
    factor_ref = "factor:v2:" + "e" * 43

    class Resolver:
        def __init__(self, **_):
            pass

        def resolve(self, **_):
            return SimpleNamespace(expr=expression)

    signal_dir = tmp_path / "signal"
    signal_dir.mkdir()
    (signal_dir / "factor_tester_signal_catalog_receipt.json").write_text(
        json.dumps({"route_observations": [{
            "pre_contract_uid": OLD, "contract_uid": NEW,
            "effective_at_ns": ROLL_NS,
        }]}),
        encoding="utf-8",
    )
    signal_ref = SignalCatalogRef(
        authority="manager-a", bundle_id="SignalBundle", member_id="signal",
        series_ref=SERIES, product_ref=PRODUCT, source_product_ref=SOURCE_PRODUCT,
        instrument_id="T.CONTINUOUS", catalog_dir=signal_dir,
        bar_type="T.CONTINUOUS-1-MINUTE-LAST-EXTERNAL",
        price_basis="causal_back_adjusted",
    )
    catalogs = CatalogSet((), (signal_ref,), ())
    monkeypatch.setattr(
        "server.services.nautilus_bridge.runtime_status.nautilus_runtime_status",
        lambda: {"compatible": True, "version": "2.0.0rc8", "expected": "2.0.0rc8"},
    )
    monkeypatch.setattr(
        "server.services.nautilus_bridge.config.compile_frozen_execution_plan",
        lambda *_args, **_kwargs: SimpleNamespace(
            factor_mode="precomputed", strategy_venue_bindings=(), venues=(),
            factor_warmup=SimpleNamespace(mode="fixed"), start_utc="2024-01-01T00:00:00Z",
        ),
    )
    monkeypatch.setattr(
        "server.services.nautilus_bridge.catalog_staging.stage_run_spec_catalogs", lambda **_: catalogs,
    )
    monkeypatch.setattr(
        "server.services.run_spec_resolution.factors.RunFactorResolver",
        Resolver,
    )
    monkeypatch.setattr(
        bridge, "catalog_set_inputs",
        lambda _catalogs: ({PRODUCT: object()}, {}, (), catalogs),
    )
    replay_call = {}

    def replay(**kwargs):
        replay_call.update(kwargs)
        return {"accepted": True}

    monkeypatch.setattr(bridge, "run_strategy_families_replay", replay)
    job_spec = {
        "owner": "alice",
        "run_spec": {"configuration": {
            "shared": {"factors": [{"ref": factor_ref}]},
            "analyses": {"backtest": {"execution": {
                "nautilus_contract": {"settings": {"factor_mode": "precomputed"}},
            }}},
        }},
    }
    plan = {
        "strategy_families": [{
            "strategy_id": "T-roll",
            "kind": "threshold",
            "parameters": {"entry_threshold": 0.5, "exit_threshold": 0.5},
            "factor_roles": {"signal": {"ref": factor_ref}},
        }],
        "catalog_staging": [{"role": "signal", "paths": [PRODUCT]}],
        "execution_binding": {"adjustment_inputs": bound},
        "run_window": {
            "start": "2024-01-01T00:00:00Z",
            "end": "2024-01-05T00:00:00Z",
        },
        "session_calendar": object(),
        "source_adapter": {},
    }

    result = bridge.run_strategy_family_run_spec(
        job_spec=job_spec, plan=plan, output_dir=tmp_path / "run",
        adjustment_reader=reader,
    )

    selector = (
        f"{_required_adjustment_operators((expression,))[0]['ratio_numerator']}|"
        f"{_required_adjustment_operators((expression,))[0]['ratio_denominator']}"
    )
    assert result == {"accepted": True}
    assert replay_call["adjustment_ratio_overrides"][PRODUCT][
        (NEW, ROLL_NS, selector)
    ] == ("200.0", "50")
    assert replay_call["adjustment_input_metrics"]["source_reader_calls"] == 2
    assert replay_call["adjustment_input_metrics"]["rust_plan_evaluations"] == 1
    assert {item[0] for item in calls} == {
        "https://node-a.internal", "https://node-b.internal",
    }


@pytest.mark.parametrize(
    ("factor_mode", "reuse", "expected"),
    [
        ("precomputed", False, {"CLOSE", "VWAP"}),
        ("precomputed", True, set()),
        ("incremental", True, {"CLOSE", "VWAP"}),
    ],
)
def test_native_ratio_selector_stages_only_selected_source_columns(factor_mode, reuse, expected):
    from server.modules.nautilus_workbench.execution_nodes import (
        _prepared_adjustment_input_sources,
    )

    close = AlphaColumnRef(DataColumn.CLOSE)
    ratio_inputs = {
        "ratio_numerator": close,
        "ratio_denominator": AlphaColumnRef(DataColumn.VWAP),
    }
    unbound = adjust_column(close, ContinuousAdjustmentOperator(), **ratio_inputs)
    policy = unbound.operator.manifest()
    policy.pop("reuse_source_data", None)
    adjusted = replace(
        _ref(bundle="BundleA", node="node-a", install="install-a"),
        column_key="close_adjusted", factor_name_token="CA", native_column="CA",
        adjustment={"state": "adjusted", **policy},
    )
    expression = adjust_column(
        close, ContinuousAdjustmentOperator(), **ratio_inputs,
        bundle_adjusted_data=AlphaColumnRef(adjusted), reuse_source_data=reuse,
    )
    factor_ref = "factor:v2:" + "a" * 43

    class Resolver:
        def __init__(self, **_):
            pass

        def resolve(self, **_):
            return SimpleNamespace(expr=expression)

    from unittest.mock import patch

    prepared = {
        "owner": "alice",
        "run_spec": {"configuration": {
            "shared": {
                "factors": [{"ref": factor_ref}],
                "product_selections": {"group": {"paths": [PRODUCT]}},
            },
            "analyses": {"backtest": {
                "execution": {"nautilus_contract": {"settings": {"factor_mode": factor_mode}}},
                "factor_strategy_bindings": [{
                    "strategy_id": "threshold", "binding_id": "binding-threshold",
                    "template_ref": "nautilus-factor-strategy:threshold",
                    "revision_ref": "nautilus-factor-strategy-revision:threshold:5",
                    "factor_bindings": {"signal": factor_ref},
                    "product_group_ref": "group",
                }],
            }},
        }},
    }
    with patch(
        "server.services.run_spec_resolution.factors.RunFactorResolver", Resolver,
    ):
        typed, native = _prepared_adjustment_input_sources(prepared)

    assert typed == ()
    assert {item["column"] for item in native} == expected
    assert all(item["product_ref"] == PRODUCT for item in native)
    assert bool(_required_adjustment_operators((expression,), factor_mode=factor_mode)) == bool(expected)


def test_alpha_adjusted_price_freezes_alpha_owned_roll_operator():
    from alpha.factor import ColumnRef, ContinuousAdjustmentOperator, adjust_column

    from tools.data.types import DataColumn

    close = ColumnRef(DataColumn.CLOSE)
    adjusted_close = adjust_column(
        close, ContinuousAdjustmentOperator(), direction="forward",
        ratio_numerator=close, ratio_denominator=close,
    )
    operators = _required_adjustment_operators((adjusted_close.rolling(2).mean(),))

    assert len(operators) == 1
    assert operators[0]["ratio_numerator"] == "previous_active_contract_end_close"
    assert operators[0]["ratio_denominator"] == "new_contract_previous_trading_day_close"


def test_roll_input_rejects_duplicate_frozen_bindings_before_source_reads():
    reference = _ref(bundle="BundleA", node="node-a", install="install-a")
    manifest = reference.manifest()
    binding = {
        "column_ref": manifest,
        "source_ref": "bundle-a/source-one",
    }

    with pytest.raises(ValueError, match="duplicate frozen bindings"):
        build_adjustment_ratio_overrides(
            signal_refs=(),
            operators=({
                "ratio_numerator_source_ref": manifest,
                "ratio_denominator_source_ref": manifest,
            },),
            plans=(), data_columns=(manifest,),
            bound_inputs=(binding, {**binding, "source_ref": "bundle-a/source-two"}),
            reader=lambda **_kwargs: pytest.fail("invalid binding must fail before I/O"),
        )


def test_roll_input_rejects_duplicate_contract_calendar_intervals():
    reference = {"kind": "native_column", "column": "CLOSE", "product_ref": PRODUCT}

    binding = {
        "column_ref": reference,
        "source_ref": "bundle/daily",
        "offer": {"installation": {"node_id": "node-a"}},
    }

    def reader(**_kwargs):
        return {
            "column_ref": reference,
            "source_ref": "bundle/daily", "node_id": "node-a",
            "rows": [],
            "contract_intervals": [
                {"contract_uid": OLD, "start_day": "2024-01-01", "end_day": None},
                {"contract_uid": OLD, "start_day": "2024-01-01", "end_day": None},
                {"contract_uid": NEW, "start_day": "2024-01-01", "end_day": None},
            ],
        }

    with pytest.raises(ValueError, match="duplicate or unrequested"):
        _load_panel(
            reader, binding, contract_uids=(OLD, NEW),
            start=date(2024, 1, 1), end=date(2024, 1, 5),
            remaining_rows=10,
        )


@pytest.mark.parametrize("identity_field", ["source_ref", "node_id"])
def test_roll_input_rejects_panel_from_an_unbound_source(identity_field):
    reference = {"kind": "native_column", "column": "VWAP", "product_ref": PRODUCT}
    binding = {
        "column_ref": reference,
        "source_ref": "bundle/daily",
        "offer": {"installation": {"node_id": "node-a"}},
    }

    def reader(**_kwargs):
        return {
            "column_ref": reference,
            **{"source_ref": "bundle/daily", "node_id": "node-a", identity_field: "unbound"},
            "rows": [],
            "contract_intervals": [
                {"contract_uid": OLD, "start_day": "2024-01-01", "end_day": None},
            ],
        }

    with pytest.raises(ValueError, match="does not match the frozen source and node"):
        _load_panel(
            reader, binding, contract_uids=(OLD,),
            start=date(2024, 1, 1), end=date(2024, 1, 5), remaining_rows=10,
        )


@pytest.mark.parametrize("column_name", ["OPEN_ADJUSTED", "HIGH_ADJUSTED", "LOW_ADJUSTED", "CLOSE_ADJUSTED"])
@pytest.mark.parametrize("native_string", [False, True])
def test_alpha_native_adjusted_ohlc_uses_one_policy_for_staging_and_execution(column_name, native_string):
    from alpha.factor import ColumnRef
    from server.services.nautilus_bridge.replay.factor_planning.adjustments import adjustment_planning_roots
    from tools.data.types import DataColumn, DataFreq
    from tools.factors.adapters.alpha.planning.spec import alpha_plan_spec

    column = column_name if native_string else DataColumn[column_name]
    expression = ColumnRef(column).rolling(2).mean()
    roots = adjustment_planning_roots((expression,), factor_mode="incremental")
    operators = _required_adjustment_operators(roots, factor_mode="incremental")
    plan = alpha_plan_spec(expression, products=("T",), source_freq=DataFreq.MIN1, factor_mode="incremental")

    assert len(operators) == 1
    assert plan["adjustment_operators"] == list(operators)
    assert plan["columns"] == [column_name.removesuffix("_ADJUSTED")]
    assert operators[0]["ratio_numerator"] == "previous_active_contract_end_close"
