"""Small real-market strategy Job inputs for the native dispatch tests."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pandas as pd


def strategy_job_inputs(tmp_path, monkeypatch):
    from alpha.factor import ColumnRef
    from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
    from server.services.research_run_identity import NAUTILUS_RUN_SPEC_VERSION
    from tests.nautilus_runtime import require_nautilus
    from tests.server.test_nautilus_bridge_config import _minimal_frozen
    from tests.nautilus_catalog_fixture import stage_real_contract_catalog

    require_nautilus()
    catalog = stage_real_contract_catalog(tmp_path, count=8)
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))

    strategy_id = "threshold-treasury"
    factor_ref = "factor:v2:" + "e" * 43
    outputs = ["backtest_orders", "backtest_fills"]

    class Resolver:
        def __init__(self, **_kwargs):
            pass

        def resolve(self, *, factor_ref, alias=""):
            assert factor_ref == "factor:v2:" + "e" * 43
            return SimpleNamespace(expr=ColumnRef("CLOSE"))

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver", Resolver,
    )
    receipt = json.loads((catalog.catalog_dir / "factor_tester_catalog_receipt.json").read_text())
    settings = _minimal_frozen(
        start_utc=pd.Timestamp(receipt["first_available_ns"], unit="ns", tz="UTC").isoformat(),
        end_utc=pd.Timestamp(receipt["last_available_ns"], unit="ns", tz="UTC").isoformat(),
        initial_capital_major="10000000",
        venues=[{
            "name": "CFFEX", "account_type": "MARGIN", "oms_type": "NETTING",
            "starting_balances": ["10000000 CNY"], "base_currency": "CNY",
            "native_config": {"fee_model": {"type": "zero"}},
        }],
        factor_warmup={"mode": "disabled", "diagnostic_only": True},
        instrument_execution_policy=freeze_instrument_execution_policy(
            preset="basic",
        ).manifest(),
        strategy_venue_bindings=[{
            "strategy_id": strategy_id,
            "venue_ids": ["CFFEX"],
            "product_scope_refs": ["product-group:treasuries"],
        }],
    )
    job_spec = {
        "execution_binding": {"target": {"manager_id": "fixture-manager", "node_id": "fixture-node"}},
        "run_spec": {
            "run_spec_version": NAUTILUS_RUN_SPEC_VERSION,
            "output_requests": outputs,
            "configuration": {
                "shared": {"factors": [{"ref": factor_ref}]},
                "analyses": {"backtest": {"execution": {
                    "backend": "nautilus_trader",
                    "nautilus_contract": {"settings": settings},
                }}},
            },
        },
    }
    plan = {
        "plan_version": 1,
        "kind": "nautilus_strategy_family",
        "strategy_families": [{
            "strategy_id": strategy_id, "kind": "threshold",
            "parameters": {"entry_threshold": 1, "exit_threshold": 0},
            "factor_roles": {"signal": {"ref": factor_ref}},
        }],
        "max_input_bars": 8,
        "run_window": {"start": settings["start_utc"], "end": settings["end_utc"]},
    }
    catalogs = use_routed_test_catalogs(job_spec, plan, [catalog.catalog_dir], monkeypatch)
    return job_spec, plan, catalogs


def routed_test_catalogs(directories):
    """Build typed signal and physical tapes from selected fixture Bars."""
    from pathlib import Path

    from server.services.nautilus_bridge.catalog import stage_signal_minute_catalog
    from server.services.nautilus_bridge.market_data import iter_minute_bars
    from traderesearch_data.nautilus import (
        CatalogMemberRef, CatalogSet, ContinuousAdjustmentPolicy,
        ExecutionRouteRef, SignalCatalogRef,
    )

    physical, signals, routes = [], [], []
    for directory in directories:
        folder = Path(directory)
        row = json.loads((folder / "factor_tester_catalog_receipt.json").read_text())
        uid = row["contract_uid"]
        symbol = uid.split("|")[2]
        product = f"Product/Futures/ContinuousSeries/_products/{symbol}.CFE::primary_raw"
        member = CatalogMemberRef(
            authority="test", bundle_id=row["bundle_id"] or "test",
            member_id=row["member_id"] or "fixture-minute", product_ref=product,
            source_product_ref=product, contract_uid=uid,
            catalog_dir=folder, bar_type=row["bar_type"],
        )
        # Frozen refs and receipts must identify the same member. Keep revision
        # unpinned here so retry exercises the Job's frozen market digest.
        physical_receipt_path = folder / "factor_tester_catalog_receipt.json"
        physical_receipt_path.write_text(json.dumps({
            **row, "bundle_id": member.bundle_id, "member_id": member.member_id,
        }))
        signal_folder = folder.parent / f"{folder.name}-signal"
        receipt = stage_signal_minute_catalog(
            row["source_path"], signal_folder, signal_product_ref=product,
            series_ref=product, price_basis="raw",
            adjustment_policy=ContinuousAdjustmentPolicy.raw(),
            bundle_id=member.bundle_id, member_id="fixture-signal",
            bars=iter_minute_bars(
                Path(row["source_path"]), start_ns=row["first_event_ns"],
                end_ns=row["last_event_ns"], continuous_product=product,
            ),
            max_bars=row["selected_count"],
        )
        signal = SignalCatalogRef(
            authority="test", bundle_id=receipt.bundle_id, member_id=receipt.member_id,
            series_ref=product, product_ref=product, source_product_ref=product,
            instrument_id=receipt.instrument_id, catalog_dir=signal_folder,
            bar_type=receipt.bar_type, price_basis=receipt.price_basis,
            adjustment_policy=receipt.adjustment_policy, source_revision=receipt.source_sha256,
        )
        physical.append(member)
        signals.append(signal)
        for observation in receipt.route_observations:
            assert observation["contract_uid"] == uid
            routes.append(ExecutionRouteRef(
                signal_ref=signal, execution_ref=member,
                **{key: observation[key] for key in (
                    "effective_at_ns", "observed_at_ns", "mapping_ref", "availability_basis",
                )},
            ))
    return CatalogSet(tuple(physical), tuple(signals), tuple(routes))


def use_routed_test_catalogs(job_spec, plan, directories, monkeypatch):
    """Supply typed test tapes at the same staging boundary used by durable Jobs."""
    catalogs = routed_test_catalogs(directories)
    configuration = job_spec["run_spec"]["configuration"]
    backtest = configuration["analyses"]["backtest"]
    contract = backtest["execution"]["nautilus_contract"]
    families = plan.get("resolved", plan)["strategy_families"]
    scope = "product-group:treasuries"
    configuration["shared"]["product_selections"] = {
        scope: {"paths": [signal.product_ref for signal in catalogs.signal_refs]},
    }
    if not backtest.get("factor_strategy_bindings"):
        backtest["groups"] = [
            {"id": family["strategy_id"], "product_scope_ref": scope} for family in families
        ]
    contract["settings"]["data_source_ref"] = "fixture-minute"
    contract["source_adapter"] = {"frequency": "MIN1"}
    contract["report_analysis"] = {"selection": "explicit"}
    job_spec["run_spec"].pop("data_requirements", None)
    binding = job_spec.get("execution_binding")
    if binding:
        binding.pop("inputs", None)
    count = sum(receipt["selected_count"] for receipt in (
        json.loads((ref.catalog_dir / "factor_tester_catalog_receipt.json").read_text())
        for ref in catalogs.refs
    )) * 2
    from server.services.nautilus_bridge.catalog_plan import catalog_staging_requests

    requests = catalog_staging_requests(job_spec["run_spec"])
    plan["catalog_staging"] = requests
    plan["max_input_bars"] = count
    if "resolved" in plan:
        plan["resolved"]["catalog_staging"] = requests
        plan["resolved"]["max_input_bars"] = count
    from server.services.nautilus_bridge import catalog_staging

    monkeypatch.setattr(
        "server.services.nautilus_bridge.catalog_stage_process.stage_catalogs_for_job",
        lambda *, check_cancelled, **request: catalog_staging.stage_run_spec_catalogs(**request),
    )
    monkeypatch.setattr(
        "server.services.nautilus_bridge.catalog_staging.stage_run_spec_catalogs",
        lambda **_request: catalogs,
    )
    return catalogs


def assert_official_settlement_ledgers(repository, record, catalog_receipts):
    """Reconcile native adjustments and cash independently from the fill report."""
    import csv
    from ast import literal_eval
    from decimal import Decimal

    from server.jobs.artifacts import resolve_artifact_path

    def artifact_rows(name):
        artifact = repository.load_artifact(job_id=record.job_id, name=name, owner=record.owner)
        with resolve_artifact_path(
            artifact["relative_path"], expected_hash=artifact["content_hash"],
        ).open() as stream:
            return list(csv.DictReader(stream))

    official_rows = {
        row["instrument_id"]: row["settlement_records"][0] for row in catalog_receipts
    }
    fills_by_instrument = {instrument_id: [] for instrument_id in official_rows}
    for fill in artifact_rows("fills.csv"):
        fills_by_instrument[fill["instrument_id"]].append(fill)
    positions = artifact_rows("positions.csv")
    assert {position["instrument_id"] for position in positions} == set(official_rows)
    variation = Decimal(0)
    for position in positions:
        instrument_id = position["instrument_id"]
        official = official_rows[instrument_id]
        price = Decimal(official["settlement_price"])
        positions_fills = fills_by_instrument[instrument_id]
        assert positions_fills and all(fill["order_side"] == "BUY" for fill in positions_fills)
        quantity = sum(Decimal(fill["last_qty"]) for fill in positions_fills)
        assert Decimal(position["quantity"]) == quantity
        entry_cost = sum(
            Decimal(fill["last_px"]) * Decimal(fill["last_qty"]) for fill in positions_fills
        )
        assert Decimal(position["avg_px_open"]) == entry_cost / quantity
        expected = sum(
            (price - Decimal(fill["last_px"])) * Decimal(fill["last_qty"]) * Decimal("10000")
            for fill in positions_fills
        )
        event, = literal_eval(position["adjustments"])
        assert event["adjustment_type"] == "DAILY_SETTLEMENT"
        assert int(event["ts_event"]) == official["event_ns"]
        assert event["quantity_change"] is None
        assert Decimal(event["settlement_price"]) == price
        assert event["pnl_change"] == f"{expected:.2f} CNY"
        variation += expected
    settle_time, = {row["event_ns"] for row in official_rows.values()}
    account = artifact_rows("account.csv")
    before = [Decimal(row["total"]) for row in account if pd.Timestamp(row[""]).value < settle_time]
    settled = [Decimal(row["total"]) for row in account if pd.Timestamp(row[""]).value == settle_time]
    assert settled[-1] - before[-1] == variation
