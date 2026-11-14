"""Formal RunSpec acceptance for shared Alpha plans across strategy families."""

from __future__ import annotations

import csv
from types import SimpleNamespace

from tests.nautilus_runtime import require_nautilus
from tests.server.test_nautilus_catalog_replay import _real_catalog


def _semantic_fills(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return [
            {key: value for key, value in row.items() if key != "event_id"}
            for row in csv.DictReader(stream)
        ]


def test_frozen_runspec_shares_alpha_plan_across_strategy_families(
    tmp_path, monkeypatch,
):
    """The formal Job path shares one factor root across Group and Threshold."""
    from server.services.nautilus_bridge.config import (
        freeze_instrument_execution_policy,
    )
    from server.services.nautilus_bridge.replay.run_spec import (
        run_strategy_family_run_spec,
    )
    from tests.server.test_nautilus_bridge_config import _minimal_frozen

    require_nautilus()
    catalogs = {}
    for product, month in (("T", "2403"), ("TL", "2406")):
        (tmp_path / product).mkdir()
        catalog = _real_catalog(
            tmp_path / product, code=product, month=month, count=8,
        )
        catalogs[product] = {
            "catalog_dir": str(catalog.catalog_dir),
            "contract_uid": catalog.expected_contract_uid,
        }

    factor_ref = "factor:v2:" + "e" * 43
    group_id = "strategy:group-treasuries"
    threshold_id = "strategy:threshold-treasuries"

    class Resolver:
        def __init__(self, **kwargs):
            self.resolutions = 0

        def resolve(self, *, factor_ref="", alias=""):
            from alpha.factor import ColumnRef

            self.resolutions += 1
            return SimpleNamespace(
                expr=ColumnRef("CLOSE").rolling(3)
                .semantics(min_periods=1).mean(),
            )

    resolver_instances = []

    def resolver_factory(**kwargs):
        resolver = Resolver(**kwargs)
        resolver_instances.append(resolver)
        return resolver

    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.factors.RunFactorResolver",
        resolver_factory,
    )

    outcomes = {}
    for mode in ("incremental", "precomputed"):
        execution_settings = _minimal_frozen(
            factor_mode=mode,
            factor_warmup={"mode": "disabled", "diagnostic_only": True},
            instrument_execution_policy=freeze_instrument_execution_policy(
                preset="basic",
            ).manifest(),
            venues=[{
                "name": "CFFEX",
                "account_type": "MARGIN",
                "oms_type": "HEDGING",
                "starting_balances": ["1000000 CNY"],
                "base_currency": "CNY",
            }],
            strategy_venue_bindings=[
                {
                    "strategy_id": strategy_id,
                    "venue_ids": ["CFFEX"],
                    "product_scope_refs": ["product-group:treasuries"],
                }
                for strategy_id in (group_id, threshold_id)
            ],
        )
        job_spec = {
            "_owner": "alice",
            "run_spec": {"configuration": {
                "shared": {"factors": [{"ref": factor_ref}]},
                "analyses": {"backtest": {"execution": {
                    "nautilus_contract": {"settings": execution_settings},
                }}},
            }},
        }
        plan = {
            "strategy_families": [
                {
                    "strategy_id": group_id,
                    "kind": "cross_sectional_group",
                    "parameters": {"split_count": 2, "group_index": 1},
                    "factor_roles": {"signal": {"ref": factor_ref}},
                    "products": ["T", "TL"],
                },
                {
                    "strategy_id": threshold_id,
                    "kind": "threshold",
                    "parameters": {"entry_threshold": 1, "exit_threshold": 0},
                    "factor_roles": {"signal": {"ref": factor_ref}},
                    "products": ["T", "TL"],
                },
            ],
            "catalog_inputs": catalogs,
            "max_input_bars": 16,
        }

        result = run_strategy_family_run_spec(
            job_spec=job_spec,
            plan=plan,
            output_dir=tmp_path / f"runspec-{mode}",
        )
        outcomes[mode] = (result, _semantic_fills(
            tmp_path / f"runspec-{mode}" / "fills.csv",
        ))

        assert result["factor_actors"] == 1
        assert result["factor_plan_nodes"] == 2
        assert result["strategy_publications"] == [8, 8]
        assert result["python_factor_bar_callbacks"] == 0
        assert result["trading_replay_passes"] == 1
        assert result["factor_precompute_passes"] == (
            1 if mode == "precomputed" else 0
        )
        if mode == "precomputed":
            # The budget counts timestamps; each row carries both products.
            assert result["precomputed_factor_rows"] == 8
            assert (
                result["precomputed_factor_bytes"]
                <= result["precomputed_factor_byte_budget"]
            )
        slots = result["strategy_output_slots"]
        assert slots[group_id]["signal"] == slots[threshold_id]["signal"]

    assert len(resolver_instances) == 2
    assert all(resolver.resolutions == 1 for resolver in resolver_instances)
    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[0]["orders"] == precomputed[0]["orders"]
    assert incremental[1] == precomputed[1]
