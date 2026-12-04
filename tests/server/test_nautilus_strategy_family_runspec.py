"""Formal RunSpec acceptance for shared Alpha plans across strategy families."""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from types import SimpleNamespace

import pytest

from tests.nautilus_runtime import require_nautilus
from tests.nautilus_catalog_fixture import stage_real_contract_catalog


def _semantic_fills(path):
    with path.open(newline="", encoding="utf-8") as stream:
        return [
            {key: value for key, value in row.items() if key != "event_id"}
            for row in csv.DictReader(stream)
        ]


@pytest.mark.parametrize(("stage_inputs", "fail_report", "report_enabled", "outputs"), [
    pytest.param(False, False, True, (), id="reuse"),
    pytest.param(True, False, True, (), id="stage"),
    pytest.param(True, True, True, (), id="report-error"),
    pytest.param(True, False, False, (), id="no-report"),
    pytest.param(False, False, False, ("backtest_factor_series",), id="factor-only"),
    pytest.param(False, False, False, ("backtest_fills", "backtest_factor_series"), id="fills-and-factor"),
    pytest.param(False, False, False, ("backtest_orders",), id="orders-only"),
    pytest.param(False, False, False, ("backtest_positions",), id="positions-only"),
    pytest.param(False, False, False, ("backtest_account",), id="account-only"),
    pytest.param(False, False, False, ("backtest_portfolio_equity",), id="equity-only"),
    pytest.param(False, False, False, ("backtest_turnover",), id="turnover-only"),
])
def test_frozen_runspec_shares_alpha_plan_across_strategy_families(
    tmp_path, monkeypatch, stage_inputs, fail_report, report_enabled, outputs,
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

    from tests.nautilus_strategy_job_fixture import routed_test_catalogs

    product_paths = [
        f"Product/Futures/ContinuousSeries/_products/{symbol}.CFE::primary_raw"
        for symbol in ("T", "TL")
    ]

    def make_catalogs(root):
        directories = []
        for product, month in (("T", "2403"), ("TL", "2406")):
            folder = root / product
            folder.mkdir(parents=True)
            catalog = stage_real_contract_catalog(folder, code=product, month=month, count=8)
            directories.append(catalog.catalog_dir)
        return routed_test_catalogs(directories)

    stage_roots = []
    cached_catalogs = None if stage_inputs else make_catalogs(tmp_path / "frozen")

    def stage(**kwargs):
        stage_roots.append(kwargs["target_root"])
        return cached_catalogs if cached_catalogs is not None else make_catalogs(stage_roots[-1])

    monkeypatch.setattr(
        "server.services.nautilus_bridge.catalog_staging.stage_run_spec_catalogs", stage,
    )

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
        "server.services.run_spec_resolution.factors.RunFactorResolver",
        resolver_factory,
    )

    if fail_report:
        def fail_export(_engine, destination, **_):
            assert not destination.exists()
            assert stage_roots[-1].is_dir()
            raise RuntimeError("injected report export failure")

        monkeypatch.setattr(
            "server.services.nautilus_bridge.replay.strategy.export_backtest_reports", fail_export,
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
                "native_config": {"fee_model": {"type": "zero"}},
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
        requested_outputs = ["backtest_report", "backtest_fills"] if report_enabled else list(outputs)
        job_spec = {
            "_owner": "alice",
            "run_spec": {"output_requests": requested_outputs, "configuration": {
                "shared": {
                    "factors": [{"ref": factor_ref}],
                    "product_selections": {"product-group:treasuries": {"paths": product_paths}},
                },
                "analyses": {"backtest": {"execution": {
                    "nautilus_contract": {
                        "settings": execution_settings,
                        "report_analysis": {"selection": "explicit"},
                    },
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
                    "products": product_paths[:1],
                },
                {
                    "strategy_id": threshold_id,
                    "kind": "threshold",
                    "parameters": {"entry_threshold": 1, "exit_threshold": 0},
                    "factor_roles": {"signal": {"ref": factor_ref}},
                    "products": product_paths[1:],
                },
            ],
            "source_adapter": {"frequency": "MIN1"},
            "max_input_bars": 32,
            "catalog_staging": [{"role": "signal", "paths": product_paths},
                                {"role": "execution", "paths": product_paths}],
            "run_window": {"start": execution_settings["start_utc"], "end": execution_settings["end_utc"]},
        }

        output = tmp_path / f"runspec-{mode}"
        if fail_report:
            with pytest.raises(RuntimeError, match="injected report export failure"):
                run_strategy_family_run_spec(job_spec=job_spec, plan=plan, output_dir=output)
            assert not output.exists()
            assert len(stage_roots) == 1 and not stage_roots[0].exists()
            return
        result = run_strategy_family_run_spec(job_spec=job_spec, plan=plan, output_dir=output)
        from server.jobs.report_outputs.native_backtest import NATIVE_REPORT_FILES

        report_requests = set(requested_outputs).intersection(NATIVE_REPORT_FILES)
        if report_requests:
            receipt = json.loads((output / "nautilus_receipt.json").read_text())
            expected_files = {NATIVE_REPORT_FILES[name][2] for name in report_requests}
            assert {item["name"].removesuffix(".gz") for item in receipt["artifacts"]} == expected_files
            for item in receipt["artifacts"]:
                body = (output / item["name"]).read_bytes()
                assert len(body) == item["size_bytes"]
                assert hashlib.sha256(body).hexdigest() == item["sha256"]
            assert {path.name for path in output.iterdir()} == {
                item["name"] for item in receipt["artifacts"]
            } | {"nautilus_receipt.json"}
        fills = None
        if report_enabled or "backtest_fills" in outputs:
            fills = _semantic_fills(output / "fills.csv")
            assert (output / "nautilus_receipt.json").is_file()
            if not report_enabled:
                assert {item.name for item in output.iterdir()} == {"fills.csv", "nautilus_receipt.json"}
        elif not report_requests:
            assert result["reports"] is None
            assert not output.exists()
        trace = None
        if "backtest_factor_series" in outputs:
            directory = output.with_name(f"{output.name}-factors")
            manifest = json.loads((directory / "factor_series_manifest.json").read_text())
            data = (directory / "factor_series.jsonl.gz").read_bytes()
            assert hashlib.sha256(data).hexdigest() == manifest["file"]["sha256"]
            assert manifest["products"] == product_paths
            assert manifest["market_inputs_sha256"] == result["market_inputs_sha256"]
            assert manifest["execution_routes"] == [
                {
                    "product": route["product_ref"],
                    "instrument_id": route["execution_instrument_id"],
                    "available_at_ns": str(max(route["effective_at_ns"], route["observed_at_ns"])),
                }
                for route in result["execution_route_provenance"]
            ]
            assert manifest["strategy_outputs"][group_id]["roles"]["signal"]["factor_ref"] == factor_ref
            trace = [json.loads(line) for line in gzip.decompress(data).splitlines()]
            assert len(trace) == manifest["rows"] == 8
            assert len(trace[-1]["values"]) == 2 * manifest["output_count"]
        else:
            assert "factor_series" not in result
            assert not output.with_name(f"{output.name}-factors").exists()
        outcomes[mode] = (result, fills, trace)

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

    assert len(stage_roots) == 2
    assert all(not path.exists() for path in stage_roots)
    if not stage_inputs:
        assert (tmp_path / "frozen" / "T" / "catalog").is_dir()
    assert len(resolver_instances) == 2
    assert all(resolver.resolutions == 1 for resolver in resolver_instances)
    incremental, precomputed = outcomes["incremental"], outcomes["precomputed"]
    assert incremental[0]["orders"] == precomputed[0]["orders"]
    assert incremental[1:] == precomputed[1:]

@pytest.mark.parametrize("report_analysis", [{}, {"selection": "explicit"}])
def test_native_request_for_another_test_fails_before_staging(tmp_path, monkeypatch, report_analysis):
    from server.services.nautilus_bridge.replay.run_spec import run_strategy_family_run_spec

    monkeypatch.setattr(
        "server.services.nautilus_bridge.runtime_status.nautilus_runtime_status",
        lambda: {"compatible": True},
    )
    run_spec = {
        "output_requests": ["ic_statistics"],
        "configuration": {"analyses": {"backtest": {"execution": {
            "nautilus_contract": {"settings": {}, "report_analysis": report_analysis},
        }}}},
    }
    with pytest.raises(ValueError, match="requires one of analyses: ic"):
        run_strategy_family_run_spec(
            job_spec={"run_spec": run_spec}, plan={}, output_dir=tmp_path / "outputs",
        )
    assert not list(tmp_path.iterdir())
