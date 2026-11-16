"""Exercise the frozen strategy used by the isolated real-worker verifier."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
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
from tests.benchmarks.verify_native_celery_job import build_strategy_job, checked_data_io_socket
from tests.nautilus_runtime import require_nautilus
from tests.nautilus_strategy_job_fixture import use_routed_test_catalogs
from tests.server.test_nautilus_catalog_replay import _real_catalog


@dataclass
class WorkerDataIO:
    socket_path: Path
    cache: object


@pytest.fixture
def worker_data_io(tmp_path):
    from server.data_io.service import DataIOService
    from traderesearch_data.shared_cache import CacheScope, SharedColumnarCache

    with TemporaryDirectory(prefix="tr-worker-io-", dir="/tmp") as socket_root:
        path = Path(socket_root) / "data.sock"
        cache = SharedColumnarCache(
            tmp_path / "shared-cache", CacheScope("server", "test", "platform", "local"),
        )
        service = DataIOService(socket_path=path, allowed_roots=[tmp_path], cache_factory=lambda: cache)
        server = service.bind()
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield WorkerDataIO(path, cache)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


@pytest.mark.parametrize(("profile", "mode", "transport"), [
    ("baseline", "precomputed", "catalog"),
    ("bar_volume", "precomputed", "catalog"),
    ("settlement", "precomputed", "socket"),
    ("baseline", "incremental", "socket"),
    ("baseline", "precomputed", "socket"),
    ("baseline", "precomputed", "missing_socket"),
])
def test_acceptance_fixture_uses_the_real_strategy_dispatch_and_explicit_reports(
    tmp_path, monkeypatch, request, profile, mode, transport,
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
        family_mode="threshold", factor_mode=mode, trading_start=None, diagnostic_only=True,
    )
    job_spec, plan, _, catalog_receipts, _, _ = build_strategy_job(args, "acceptance-unit")
    if mode == "incremental":
        from server.jobs.planning.nautilus_strategy_families import freeze_strategy_families

        shared = job_spec["run_spec"]["configuration"]["shared"]
        strategy = plan["strategy_families"][0]
        plan["strategy_families"] = freeze_strategy_families([{
            "strategy_id": strategy["strategy_id"],
            "strategy_kind": strategy["kind"],
            "parameters": strategy["parameters"],
            "requirements": {"factor_bindings": {"signal": shared["factors"][0]["ref"]}},
        }], shared)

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
    use_routed_test_catalogs(
        job_spec, plan, [item["catalog_path"] for item in products], monkeypatch,
    )
    expected_bars *= 2
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.delenv("FACTORTESTER_COUCHDB_URL", raising=False)

    data_io = None
    if transport == "socket":
        data_io = request.getfixturevalue("worker_data_io")
        socket_path = checked_data_io_socket(data_io.socket_path)
        monkeypatch.setenv("TR_DATA_IO_SOCKET_PATH", str(socket_path))
    elif transport == "missing_socket":
        with TemporaryDirectory(prefix="tr-worker-missing-", dir="/tmp") as root:
            monkeypatch.setenv("TR_DATA_IO_SOCKET_PATH", str(Path(root) / "unserved.sock"))
    else:
        monkeypatch.delenv("TR_DATA_IO_SOCKET_PATH", raising=False)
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
    if transport == "missing_socket":
        assert result["status"] == "failed", terminal.error
        assert terminal.error["code"] == "nautilus_strategy_failed"
        assert "No such file" in terminal.error["message"]
        assert not repository.list_artifacts(job_id=record.job_id, owner=record.owner)
        return
    assert result["status"] == "succeeded", terminal.error
    assert terminal.worker_pid == os.getpid()
    assert terminal.result_summary["bars"] == expected_bars
    assert terminal.result_summary["settlements"] == len(settlement_inputs)
    assert terminal.result_summary["factor_actors"] == 1
    assert terminal.result_summary["factor_mode"] == mode
    assert terminal.result_summary["input_transport"] == ("shared" if data_io else "catalog")
    if mode == "precomputed":
        assert terminal.result_summary["factor_precompute_replay"]["input_transport"] == (
            "shared" if data_io else "catalog"
        )
    if data_io:
        assert len(list(data_io.cache.root.glob("*.arrow"))) >= 2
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

def test_worker_verifier_requires_a_ready_data_io_socket(tmp_path):
    with pytest.raises(FileNotFoundError):
        checked_data_io_socket(tmp_path / "missing.sock")
    wrong = tmp_path / "not-a-socket"
    wrong.touch()
    with pytest.raises(ValueError, match="not ready"):
        checked_data_io_socket(wrong)


def test_t_tl_window_freezes_the_bundle_and_requests_both_catalog_roles(monkeypatch):
    from tests.benchmarks.native_t_tl_job import T_TL_SIGNAL_PATHS

    monkeypatch.setenv("TR_MAX_INPUT_BARS", "2000000")
    args = SimpleNamespace(
        t_tl_window=("2024-02-19T06:30:00Z", "2024-02-21T02:30:00Z"),
        complex_match=False, frozen_factors_file=None, family_mode="threshold",
        factor_mode="incremental", trading_start="2024-02-19T07:00:00Z", diagnostic_only=False,
    )
    job_spec, plan, manifest, receipts, _, _ = build_strategy_job(args, "isolated-acceptance")
    assert manifest == {"input_kind": "local_t_tl_bundle"}
    assert receipts == []
    assert "catalog_inputs" not in plan
    assert plan["max_input_bars"] == 2_000_000
    assert plan["run_window"]["start"] == "2024-02-19T06:30:00+00:00"
    assert plan["resolved"]["execution"]["start_utc"] == "2024-02-19T07:00:00+00:00"
    assert [(row["role"], row["paths"]) for row in plan["catalog_staging"]] == [
        ("signal", list(T_TL_SIGNAL_PATHS)), ("execution", list(T_TL_SIGNAL_PATHS)),
    ]
    for item in job_spec["execution_binding"]["inputs"]:
        assert item["offer"]["installation"]["bundle_id"] == "Local"
        assert item["offer"]["installation"]["node_id"] == "isolated-acceptance"
        assert item["runtime_adapter"]["member_key"] == "LocalCNFuturesContractMIN1"
