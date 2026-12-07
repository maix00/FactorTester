from __future__ import annotations

from dataclasses import asdict, replace
from datetime import date
from types import SimpleNamespace

import pytest

from server.manager.services import execution_adjustments
from traderesearch_data.execution import BarOffer, BundleInstallation
from tools.data.types import DataColumnRef


PRODUCT = "Product/Futures/ContinuousSeries/_products/T.CFE"


def test_manager_forwards_each_exact_ratio_ref_to_its_bound_node(monkeypatch):
    refs = []
    nodes = []
    bindings = []
    for suffix in ("a", "b"):
        installation = BundleInstallation(
            authority="manager-a", node_id=f"node-{suffix}",
            installation_id=f"installation-{suffix}",
            bundle_id=f"Bundle{suffix.upper()}", bundle_version="3",
            bundle_fingerprint="sha256:" + suffix * 64,
            owner="alice",
        )
        offer = BarOffer(
            installation=installation, member_id="daily",
            product_ref=PRODUCT, bar_spec="1-DAY-LAST-EXTERNAL",
            price_basis="raw", time_semantics="interval_end",
            fields=("close",), coverage_start_ns=1, coverage_end_ns=2,
            available=True,
        )
        reference = DataColumnRef(
            column_key="daily_close", factor_name_token="DC",
            value_type="float64", authority="manager-a",
            bundle_id=installation.bundle_id, bundle_version="3",
            bundle_fingerprint=installation.bundle_fingerprint,
            member_id="daily", installation_ref=installation.installation_ref,
            node_id=installation.node_id, product_ref=PRODUCT,
            series_ref=PRODUCT + "::daily",
            source_column="CLOSE", native_column="CLOSE",
            adjustment={"state": "raw", "method": "none", "direction": "none",
                        "price_basis": "raw", "anchor": "none"},
        )
        ref = reference.manifest()
        source_ref = offer.source_ref
        refs.append((ref, source_ref, installation.node_id))
        bindings.append({
            "column_ref": ref, "source_ref": source_ref,
            "offer": asdict(offer),
        })
        # One installation member can publish T and TL with the same source_ref.
        neighboring_product = replace(offer, product_ref=PRODUCT.replace("/T.", "/TL."))
        assert neighboring_product.source_ref == source_ref
        unrelated_member = replace(
            offer, installation=replace(installation, installation_id="other-installation"),
        )
        nodes.append({
            "online": True,
            "capabilities": {
                "execution_target": {
                    "manager_id": "manager-a", "node_id": installation.node_id,
                },
                "offers": [asdict(offer), asdict(neighboring_product), asdict(unrelated_member)],
                "market_endpoint": f"https://{installation.node_id}.internal",
            },
        })

    class Repository:
        def list_worker_targets(self):
            return nodes

    calls = []

    class Client:
        def __init__(self, endpoint, **_):
            self.endpoint = endpoint

        def post_json(self, path, payload):
            assert path == "/api/execution/market/adjustment-inputs"
            calls.append((self.endpoint, payload["column_ref"]))
            index = 0 if "node-a" in self.endpoint else 1
            ref, source_ref, node_id = refs[index]
            assert payload["column_ref"] == ref
            return {
                "source_ref": source_ref, "node_id": node_id,
                "column_ref": ref,
                "contract_intervals": [{
                    "contract_uid": "CFFEX|F|T|2403",
                    "start_day": "2024-01-01", "end_day": None,
                }],
                "rows": [{
                    "contract_uid": "CFFEX|F|T|2403",
                    "trading_day": "2024-01-03", "value": "100.25",
                }],
            }

    monkeypatch.setattr(execution_adjustments, "ServiceHTTPClient", Client)
    monkeypatch.setattr(execution_adjustments, "configured_client", lambda _name: object())
    record = SimpleNamespace(
        owner="alice", job_spec={"execution_binding": {
            "adjustment_inputs": bindings,
        }},
    )
    state = SimpleNamespace(server_id="manager-a", job_repository=Repository())

    results = [execution_adjustments.read_bound_adjustment_inputs(
        state, record=record, request={
            "column_ref": ref, "contract_uids": ["CFFEX|F|T|2403"],
            "start_date": "2024-01-01", "end_date": "2024-01-05",
            "max_rows": 20,
        },
    ) for ref, _source_ref, _node_id in refs]

    assert [item[0] for item in calls] == [
        "https://node-a.internal", "https://node-b.internal",
    ]
    assert [item["rows"][0]["value"] for item in results] == ["100.25", "100.25"]
    assert [item["node_id"] for item in results] == ["node-a", "node-b"]

    offers = nodes[0]["capabilities"]["offers"]
    offers.append(offers[0])
    with pytest.raises(ValueError, match="Bundle installation changed"):
        execution_adjustments.read_bound_adjustment_inputs(
            state, record=record, request={
                "column_ref": refs[0][0], "contract_uids": ["CFFEX|F|T|2403"],
                "start_date": "2024-01-01", "end_date": "2024-01-05",
                "max_rows": 20,
            },
        )
    assert len(calls) == 2


def test_local_adjustment_column_never_substitutes_native_vwap(tmp_path, monkeypatch):
    import pyarrow as pa
    import pyarrow.parquet as pq
    import sources.LocalCNFutures as bundle
    from sources.LocalCNFutures import nautilus_catalog

    uid = "CFFEX|F|T|2403"
    term, roller = tmp_path / "daily.parquet", tmp_path / "roller.parquet"
    pq.write_table(pa.table({
        "PRODUCT": ["T.CFE"], "CONTRACT_UID": [uid],
        "TRADING_DAY": [date(2024, 1, 3)],
        "VWAP": [102.0], "AUCTION_VWAP": [101.0],
    }), term)
    pq.write_table(pa.table({
        "PRODUCT": ["T.CFE"], "CONTRACT_UID": [uid],
        "STARTDATE": [date(2023, 12, 1)], "ENDDATE": [date(2024, 3, 8)],
    }), roller)
    monkeypatch.setattr(bundle, "TERM_STRUCTURE_PATH", term)
    monkeypatch.setattr(bundle, "ROLLER_INFO_PATH", roller)
    monkeypatch.setattr(nautilus_catalog, "_signal_selection", lambda _: {
        "backing_product_name": "T.CFE",
    })
    offer = SimpleNamespace(product_ref=PRODUCT, member_id="daily")
    options = {
        "offer": offer, "contract_uids": [uid], "max_rows": 2,
        "start_date": "2024-01-03", "end_date": "2024-01-03",
    }
    column_ref = {
        "product_ref": PRODUCT, "member_id": "daily",
        "source_column": "AUCTION_VWAP", "native_column": "VWAP",
    }
    explicit = nautilus_catalog.read_adjustment_inputs(column_ref=column_ref, **options)
    native = nautilus_catalog.read_adjustment_inputs(
        column_ref={"kind": "native_column", "column": "VWAP", "product_ref": PRODUCT},
        **options,
    )
    assert explicit["rows"][0]["value"] == "101.0"
    assert native["rows"][0]["value"] == "102.0"
    with pytest.raises(ValueError, match="adjustment source column.*MISSING_AUCTION.*missing"):
        nautilus_catalog.read_adjustment_inputs(
            column_ref={**column_ref, "source_column": "MISSING_AUCTION"}, **options,
        )
