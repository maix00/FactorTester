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
    from tests.server.test_nautilus_catalog_replay import _real_catalog

    require_nautilus()
    catalog = _real_catalog(tmp_path, count=8)
    monkeypatch.setenv("FACTORTESTER_NAUTILUS_CATALOG_ROOT", str(tmp_path))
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
            "products": ["T"],
        }],
        "catalog_inputs": {"T": {
            "catalog_dir": str(catalog.catalog_dir),
            "contract_uid": catalog.expected_contract_uid,
        }},
        "max_input_bars": 8,
        "run_window": {"start": settings["start_utc"], "end": settings["end_utc"]},
    }
    return job_spec, plan
