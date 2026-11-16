"""Exercise the frozen strategy used by the isolated real-worker verifier."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from server.jobs.dispatch import DispatchMessage, DispatchOutbox
from server.jobs.dispatch.worker import DispatchWorker
from server.jobs.models import JobRecord
from server.jobs.repository.sqlite import JobRepository
from server.jobs.states import JobStatus
from server.services.nautilus_bridge.job_executor import (
    NAUTILUS_BACKTEST_RUNNER_PATH,
    NautilusJobExecutor,
)
from server.services.research_run_identity import hash_run_spec
from tests.benchmarks.verify_native_celery_job import build_strategy_job
from tests.nautilus_runtime import require_nautilus
from tests.server.test_nautilus_catalog_replay import _real_catalog


@pytest.mark.parametrize("profile", ["baseline", "bar_volume", "settlement"])
def test_acceptance_fixture_uses_the_real_strategy_dispatch_and_explicit_reports(
    tmp_path, monkeypatch, profile,
):
    require_nautilus()
    path = tmp_path / "manifest.json"
    products = []
    settlement_inputs = {}
    expected_bars = 128
    rule_ref = None
    for code, month in (("T", "2403"), ("TL", "2406")):
        folder = tmp_path / code
        folder.mkdir()
        if profile == "settlement":
            from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog
            from tests.server.test_nautilus_bridge_dmtm import _real_settlement_catalog_input

            source, official, options, _price = _real_settlement_catalog_input(code, month)
            catalog_dir = folder / "catalog"
            receipt = stage_contract_minute_catalog(source, catalog_dir, settlement_input=official, **options)
            settlement_inputs[receipt.instrument_id] = {
                "contract_uid": receipt.contract_uid,
                "source_sha256": official.source_sha256,
                "trading_days": sorted(day.isoformat() for day in official.trading_days),
            }
            rule_ref = official.rule_set_ref
        else:
            catalog_dir = _real_catalog(folder, code=code, month=month, count=64).catalog_dir
        products.append({"product": code, "catalog_path": str(catalog_dir)})
    path.write_text(json.dumps({"products": products}))
    args = SimpleNamespace(
        manifest=path, complex_match=False, frozen_factors_file=None,
        family_mode="threshold", trading_start=None, diagnostic_only=True,
    )
    job_spec, plan, _, catalog_receipts, _, _ = build_strategy_job(args, "acceptance-unit")
    backtest = job_spec["run_spec"]["configuration"]["analyses"]["backtest"]
    settings = backtest["execution"]["nautilus_contract"]["settings"]
    settings["venues"][0]["native_config"]["liquidity_consumption"] = profile == "bar_volume"
    if settlement_inputs:
        from server.services.nautilus_bridge.config import freeze_instrument_execution_policy

        settings["instrument_execution_policy"] = freeze_instrument_execution_policy(
            preset="custom", settlement_rule_set_ref=rule_ref,
            cost_basis_instrument_overrides={"T2403.CFFEX": "FIFO"},
        ).manifest()
        plan["settlement_inputs"] = settlement_inputs
        expected_bars = sum(receipt["selected_count"] for receipt in catalog_receipts)
    monkeypatch.setenv("FACTORTESTER_NAUTILUS_CATALOG_ROOT", str(tmp_path))
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.delenv("FACTORTESTER_COUCHDB_URL", raising=False)

    repository = JobRepository(tmp_path / "jobs.sqlite")
    record = repository.create(JobRecord(
        job_id="acceptance-unit", run_id="acceptance-unit", owner="alice",
        owner_issuer="https://identity.invalid/realms/acceptance",
        owner_subject="alice-acceptance", workspace_id="acceptance-unit",
        kind="backtest", status=JobStatus.SUBMITTED, deployment_id="acceptance-unit",
        service_port=8000, runner_path=NAUTILUS_BACKTEST_RUNNER_PATH,
        job_spec=job_spec, run_spec_hash=hash_run_spec(job_spec["run_spec"]),
        execution_plan=plan,
    ))
    repository.transition(record.job_id, JobStatus.PLANNING)
    repository.transition(record.job_id, JobStatus.QUEUED)
    outbox = DispatchOutbox(repository.db_path)
    message = outbox.get((record.job_id, record.attempt)).message

    assert isinstance(message, DispatchMessage)
    result = DispatchWorker(repository).execute(message, NautilusJobExecutor())
    terminal = repository.require(record.job_id)
    assert result["status"] == "succeeded", terminal.error
    assert terminal.worker_pid == os.getpid()
    assert terminal.result_summary["bars"] == expected_bars
    assert terminal.result_summary["settlements"] == len(settlement_inputs)
    assert terminal.result_summary["factor_actors"] == 1
    assert len(terminal.result_summary["market_inputs_sha256"]) == 64
    artifacts = {
        item["name"] for item in repository.list_artifacts(job_id=record.job_id, owner=record.owner)
    }
    assert artifacts == {
        "tearsheet.html", "orders.csv", "fills.csv", "positions.csv", "account.csv",
        "nautilus_receipt.json",
    }

def test_market_inputs_digest_survives_result_projection():
    from server.jobs.result_projection import _bounded_summary

    digest = "b" * 64
    summary = _bounded_summary(
        {"other": "x" * 150, "market_inputs_sha256": digest}, max_bytes=225,
    )
    assert summary["summary_truncated"]
    assert summary["market_inputs_sha256"] == digest
