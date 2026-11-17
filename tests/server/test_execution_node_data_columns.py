from dataclasses import asdict
import json
from pathlib import Path

import pytest

from server.modules.nautilus_workbench import execution_nodes
from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.execution import BarOffer, BundleInstallation


ROOT = Path(__file__).resolve().parents[2]
PRODUCT_REF = "product:Product/Futures/ContinuousSeries/_products/T::main"


def _offers(bundle):
    fingerprint = bundle_content_fingerprint(bundle)
    result = []
    for node, member_id, installation_id in (
        ("node-a", "LocalCNFuturesMIN1", "signal-a"),
        ("node-a", "LocalCNFuturesContractMIN1", "contract-a"),
        ("node-b", "LocalCNFuturesMIN1", "signal-b"),
    ):
        installation = BundleInstallation(
            authority="manager-a", node_id=node, installation_id=installation_id,
            bundle_id=bundle.bundle_id, bundle_version=bundle.version,
            bundle_fingerprint=fingerprint, owner="platform",
        )
        offer = BarOffer(
            installation=installation, member_id=member_id, product_ref=PRODUCT_REF,
            bar_spec="1-MINUTE-LAST-EXTERNAL", price_basis="raw",
            time_semantics="interval_end", fields=("close",),
            coverage_start_ns=1, coverage_end_ns=2, available=True,
        )
        result.append({**asdict(offer), "source_ref": offer.source_ref})
    return result


@pytest.fixture
def member_scoped_directory(monkeypatch):
    raw = json.loads((ROOT / "sources/Local/bundle.json").read_text())
    contract = next(item for item in raw["members"]
                    if item["id"] == "LocalCNFuturesContractMIN1")
    contract["data_columns"] = [{
        "key": "contract_close_adjusted", "value_type": "float64",
        "source_column": "contract_adjusted_close", "native_column": "CA",
        "factor_name_token": "CA",
        "labels": {"zh": "合约复权收盘价", "en": "Contract adjusted close"},
        "adjustment": {
            "state": "adjusted", "method": "ratio", "direction": "backward",
            "price_basis": "previous_trading_day_close", "anchor": "first_contract",
            "provenance": "contract-adjustment-v1",
        },
    }]
    bundle = parse_bundle_manifest(raw)
    monkeypatch.setattr("sources.registry.installed_bundles", lambda: (bundle,))
    rows = []
    for index, raw_offer in enumerate(_offers(bundle)):
        node = raw_offer["installation"]["node_id"]
        rows.append({
            "route_id": f"route-{index}",
            "target": {"node_id": node},
            "offers": [raw_offer],
        })
    monkeypatch.setattr(execution_nodes, "visible_targets", lambda _owner: rows)
    return bundle


def test_column_options_keep_member_node_installation_and_series_identity(member_scoped_directory):
    first = execution_nodes.data_column_options(
        "alice", product_ref=PRODUCT_REF, limit=2,
    )
    second = execution_nodes.data_column_options(
        "alice", product_ref=PRODUCT_REF, offset=2, limit=2,
    )
    options = first["options"] + second["options"]

    assert first["total"] == 3 and first["has_more"] is True
    assert second["total"] == 3 and second["has_more"] is False
    identities = {
        (item["value"]["node_id"], item["value"]["member_id"],
         item["value"]["column_key"], item["value"]["installation_ref"])
        for item in options
    }
    assert len(identities) == 3
    assert {(node, member, column) for node, member, column, _ in identities} == {
        ("node-a", "LocalCNFuturesMIN1", "close_adjusted"),
        ("node-b", "LocalCNFuturesMIN1", "close_adjusted"),
        ("node-a", "LocalCNFuturesContractMIN1", "contract_close_adjusted"),
    }
    assert all(item["value"]["product_ref"] == PRODUCT_REF for item in options)
    assert all(item["value"]["series_ref"] == PRODUCT_REF for item in options)
    assert next(item for item in options if item["value"]["member_id"] == "LocalCNFuturesContractMIN1")["column_labels"]["en"] == "Contract adjusted close"


def test_column_options_search_and_filters_are_bounded_and_member_specific(member_scoped_directory):
    result = execution_nodes.data_column_options(
        "alice", product_ref=PRODUCT_REF, node_id="node-a", member_id="LocalCNFuturesContractMIN1",
        query="contract adjusted", limit=10,
    )

    assert result["total"] == 1
    ref = result["options"][0]["value"]
    assert ref["node_id"] == "node-a"
    assert ref["member_id"] == "LocalCNFuturesContractMIN1"
    assert ref["column_key"] == "contract_close_adjusted"
    assert ref["factor_name_token"] == "CA"


def test_authoring_service_exposes_column_options_as_a_paginated_endpoint(member_scoped_directory):
    from server.manager.services.test_authoring import TestAuthoringService

    service = TestAuthoringService()
    path = "/api/test-authoring/data-column-options"
    assert service.handles(path, "GET")
    result = service.get(path, owner="alice", query={"product_ref": [PRODUCT_REF], "limit": ["1"]})

    assert result.payload["success"] is True
    assert result.payload["total"] == 3
    assert len(result.payload["options"]) == 1
    assert result.payload["options"][0]["value"]["product_ref"] == PRODUCT_REF


def test_adjustment_inputs_bind_same_product_column_by_bundle_and_node_identity(
    member_scoped_directory, monkeypatch,
):
    from copy import deepcopy

    raw = json.loads((ROOT / "sources/Local/bundle.json").read_text())
    second_raw = deepcopy(raw)
    second_raw["bundle_id"] = "LocalAlt"
    second_raw["label"] = "Alternate local history"
    second_bundle = parse_bundle_manifest(second_raw)
    monkeypatch.setattr(
        "sources.registry.installed_bundles",
        lambda: (member_scoped_directory, second_bundle),
    )
    first_offer = next(
        item for item in _offers(member_scoped_directory)
        if item["installation"]["node_id"] == "node-a"
        and item["member_id"] == "LocalCNFuturesMIN1"
    )
    fingerprint = bundle_content_fingerprint(second_bundle)
    installation = BundleInstallation(
        authority="manager-a", node_id="node-b", installation_id="alt-b",
        bundle_id=second_bundle.bundle_id, bundle_version=second_bundle.version,
        bundle_fingerprint=fingerprint, owner="platform",
    )
    second_offer = BarOffer(
        installation=installation, member_id="LocalCNFuturesMIN1",
        product_ref=PRODUCT_REF, bar_spec="1-MINUTE-LAST-EXTERNAL",
        price_basis="raw", time_semantics="interval_end", fields=("close",),
        coverage_start_ns=1, coverage_end_ns=2, available=True,
    )
    rows = [
        {"route_id": "route-a", "target": {"node_id": "node-a"},
         "offers": [first_offer]},
        {"route_id": "route-b", "target": {"node_id": "node-b"},
         "offers": [{**asdict(second_offer), "source_ref": second_offer.source_ref}]},
    ]
    monkeypatch.setattr(execution_nodes, "visible_targets", lambda _owner: rows)
    first_option = execution_nodes.data_column_options(
        "alice", product_ref=PRODUCT_REF, bundle_id="Local", node_id="node-a",
    )["options"][0]
    second_option = execution_nodes.data_column_options(
        "alice", product_ref=PRODUCT_REF, bundle_id="LocalAlt", node_id="node-b",
    )["options"][0]

    bound = execution_nodes.bind_adjustment_input_columns(
        (first_option["value"], second_option["value"]), rows,
    )

    assert [item["column_ref"] for item in bound] == [
        first_option["value"], second_option["value"],
    ]
    assert [item["source_ref"] for item in bound] == [
        first_offer["source_ref"], second_offer.source_ref,
    ]
    assert [item["offer"]["installation"]["node_id"] for item in bound] == [
        "node-a", "node-b",
    ]

    # Selecting only Local for executable Bars must not drop a qualified
    # adjustment leaf from LocalAlt on a second authorized node.
    from types import SimpleNamespace

    calls = []

    def bind(**values):
        calls.append(values)
        return {"target": values["target"], "inputs": []}

    monkeypatch.setattr(execution_nodes, "node_service", lambda: SimpleNamespace(bind=bind))
    monkeypatch.setattr(
        execution_nodes, "_prepared_adjustment_input_sources",
        lambda _prepared: ((second_option["value"],), ()),
    )
    prepared = {
        "owner": "alice", "analyses": ["backtest"],
        "run_spec": {
            "data_requirements": [{"product_ref": PRODUCT_REF}],
            "configuration": {"shared": {"product_selections": {"scope": {"paths": [PRODUCT_REF]}}}},
        },
    }
    selection = {
        "mode": "manual", "target": rows[0]["target"],
        "bundles": [{"bundle_id": "Local", "owner": "platform"}],
        "sources": {PRODUCT_REF: first_offer["source_ref"]},
    }
    execution = execution_nodes.bind_prepared_execution(prepared, selection)
    assert execution["adjustment_inputs"] == [bound[1]]
    assert calls[0]["selections"] == {PRODUCT_REF: first_offer["source_ref"]}

    monkeypatch.setattr(execution_nodes, "visible_targets", lambda _owner: rows[:1])
    with pytest.raises(PermissionError, match="unavailable, ambiguous, or unauthorized"):
        execution_nodes.bind_prepared_execution(prepared, selection)


@pytest.mark.parametrize("origin", ["public", "cli", "mixed"])
def test_prepared_backtest_binds_only_selected_factors_roll_input_columns(monkeypatch, origin):
    from types import SimpleNamespace
    from alpha.factor import ColumnRef as AlphaColumnRef, ContinuousAdjustmentOperator, adjust_column
    from tools.data.types import DataColumnRef
    from server.modules.nautilus_workbench.execution_nodes import (
        _prepared_adjustment_input_sources,
    )

    def ref(node, bundle):
        return DataColumnRef(
            column_key="daily_vwap", factor_name_token="VW",
            value_type="float64", authority="manager-a", bundle_id=bundle,
            bundle_version="1", bundle_fingerprint="sha256:" + ("a" if node == "node-a" else "b") * 64,
            member_id="daily", installation_ref=f"install-{node}", node_id=node,
            product_ref=PRODUCT_REF, series_ref=PRODUCT_REF,
            source_column="VWAP", native_column="VWAP",
            adjustment={"state": "raw", "method": "none", "direction": "none",
                        "price_basis": "raw", "anchor": "none"},
        )

    numerator, denominator = ref("node-a", "BundleA"), ref("node-b", "BundleB")
    operator = ContinuousAdjustmentOperator(
        ratio_numerator_source_ref=json.dumps(numerator.manifest()),
        ratio_denominator_source_ref=json.dumps(denominator.manifest()),
    )
    expression = adjust_column(AlphaColumnRef(numerator), operator)

    resolved = []

    class Resolver:
        def __init__(self, **_):
            pass

        def resolve(self, *, factor_ref):
            resolved.append(factor_ref)
            return SimpleNamespace(expr=expression)

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver", Resolver,
    )
    factor_ref = "factor:v2:" + "a" * 43
    prepared = {
        "owner": "alice",
        "run_spec": {"configuration": {
            "shared": {
                "factors": [{"ref": factor_ref}],
                "product_selections": {"group": {"paths": [PRODUCT_REF]}},
            },
            "analyses": {"backtest": {"factor_strategy_bindings": [{
                "template_ref": "nautilus-factor-strategy:threshold",
                "revision_ref": "nautilus-factor-strategy-revision:threshold:1",
                "strategy_id": "threshold-a", "binding_id": "binding-a",
                "factor_bindings": {"signal": factor_ref},
                "product_group_ref": "group",
                "parameters": {
                    "entry_threshold": 1, "exit_threshold": 0,
                    "side_mode": "long_only",
                },
            }]}}
        }},
    }

    run_spec = prepared["run_spec"]
    configuration = run_spec["configuration"]
    backtest = configuration["analyses"]["backtest"]
    cli_ref = "factor:v2:" + "b" * 43
    if origin == "cli":
        backtest.pop("factor_strategy_bindings")
    if origin in {"cli", "mixed"}:
        configuration["shared"]["factors"].append({"ref": cli_ref})
        backtest["groups"] = [{"id": "cli-a", "product_scope_ref": "group"}]
        run_spec["strategy_plan"] = [{
            "strategy_id": "cli-a", "strategy_kind": "threshold",
            "requirements": {"factor_bindings": {"signal": cli_ref}},
        }]

    references, _ = _prepared_adjustment_input_sources(prepared)

    expected = ([factor_ref] if origin != "cli" else []) + ([cli_ref] if origin != "public" else [])
    assert resolved == expected
    assert {item["installation_ref"] for item in references} == {
        "install-node-a", "install-node-b",
    }


@pytest.mark.parametrize("kwargs", [
    {"product_ref": ""},
    {"product_ref": PRODUCT_REF, "limit": 101},
    {"product_ref": PRODUCT_REF, "offset": 10_001},
    {"product_ref": PRODUCT_REF, "node_id": "x" * 257},
])
def test_column_options_reject_invalid_query_limits(member_scoped_directory, kwargs):
    with pytest.raises(ValueError):
        execution_nodes.data_column_options("alice", **kwargs)
