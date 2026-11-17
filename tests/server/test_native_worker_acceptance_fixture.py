"""Exercise the frozen strategy used by the isolated real-worker verifier."""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace

import pandas as pd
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
from tests.nautilus_catalog_fixture import (
    LOCAL_CNFUTURES_ROOT, real_settlement_catalog_input, stage_real_contract_catalog,
)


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
    ("historical_fees", "precomputed", "catalog"),
    ("historical_fees", "incremental", "catalog"),
    ("settlement", "precomputed", "socket"),
    ("baseline", "incremental", "socket"),
    ("baseline", "precomputed", "socket"),
    ("baseline", "precomputed", "missing_socket"),
    ("cancel_after_staging", "precomputed", "catalog"),
    ("cancel_after_export", "incremental", "catalog"),
    ("cancel_in_replay", "incremental", "socket"),
    ("cancel_in_replay", "precomputed", "socket"),
])
def test_acceptance_fixture_uses_the_real_strategy_dispatch_and_explicit_reports(
    tmp_path, monkeypatch, request, profile, mode, transport,
):
    require_nautilus()
    catalog_dirs = []
    catalog_receipts = []
    settlement_inputs = {}
    expected_bars = 128
    rule_ref = None
    for code, month in (("T", "2403"), ("TL", "2406")):
        folder = tmp_path / code
        folder.mkdir()
        if profile == "settlement":
            from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

            source, official, options, _price = real_settlement_catalog_input(code, month)
            catalog_dir = folder / "catalog"
            receipt = stage_contract_minute_catalog(source, catalog_dir, settlement_input=official, **options)
            settlement_inputs[receipt.instrument_id] = {
                "contract_uid": receipt.contract_uid,
                "source_sha256": official.source_sha256,
                "trading_days": sorted(day.isoformat() for day in official.trading_days),
            }
            rule_ref = official.rule_set_ref
        else:
            catalog_dir = stage_real_contract_catalog(folder, code=code, month=month, count=64).catalog_dir
        catalog_dirs.append(catalog_dir)
        catalog_receipts.append(json.loads(
            (catalog_dir / "factor_tester_catalog_receipt.json").read_text()
        ))
    args = SimpleNamespace(
        t_tl_window=(
            pd.Timestamp(min(row["first_available_ns"] for row in catalog_receipts), tz="UTC").isoformat(),
            pd.Timestamp(max(row["last_available_ns"] for row in catalog_receipts), tz="UTC").isoformat(),
        ),
        complex_match=False, frozen_factors_file=None, family_mode="threshold",
        factor_mode=mode, trading_start=None, diagnostic_only=True,
    )
    job_spec, plan, _, _ = build_strategy_job(args, "acceptance-unit")

    backtest = job_spec["run_spec"]["configuration"]["analyses"]["backtest"]
    settings = backtest["execution"]["nautilus_contract"]["settings"]
    settings["venues"][0]["native_config"]["liquidity_consumption"] = profile == "bar_volume"
    if profile == "historical_fees":
        from server.services.nautilus_bridge.historical_fees import native_fee_schedule_ref

        venue = settings["venues"][0]
        contracts = {
            row["instrument_id"]: [[
                row["first_event_ns"] - 60_000_000_000, "10000",
                [["0", rate]] * 3,
            ]]
            for row, rate in zip(catalog_receipts, ("6", "9"), strict=True)
        }
        venue["native_config"]["fee_model"] = {
            "type": "historical_schedule", "schedule_ref": native_fee_schedule_ref(contracts),
        }
        backtest["execution"]["nautilus_contract"]["historical_fee_schedules"] = {
            venue["name"]: contracts,
        }
    if settlement_inputs:
        from server.services.nautilus_bridge.config import freeze_instrument_execution_policy

        settings["instrument_execution_policy"] = freeze_instrument_execution_policy(
            preset="custom", settlement_rule_set_ref=rule_ref,
            cost_basis_instrument_overrides={"T2403.CFFEX": "FIFO"},
        ).manifest()
        plan["settlement_inputs"] = settlement_inputs
        expected_bars = sum(receipt["selected_count"] for receipt in catalog_receipts)
    use_routed_test_catalogs(
        job_spec, plan, catalog_dirs, monkeypatch,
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

    if profile == "cancel_after_staging":
        from server.services.nautilus_bridge import catalog_staging

        stage = catalog_staging.stage_run_spec_catalogs

        def stage_then_cancel(**kwargs):
            catalogs = stage(**kwargs)
            repository.request_cancel(record.job_id, owner=record.owner, reason="test cancellation")
            return catalogs

        monkeypatch.setattr(catalog_staging, "stage_run_spec_catalogs", stage_then_cancel)

    if profile == "cancel_after_export":
        from server.services.nautilus_bridge.replay import strategy

        export = strategy.export_backtest_reports

        def export_then_cancel(*args, **kwargs):
            report = export(*args, **kwargs)
            repository.request_cancel(record.job_id, owner=record.owner, reason="test cancellation")
            return report

        monkeypatch.setattr(strategy, "export_backtest_reports", export_then_cancel)

    handles_received = 0
    if profile == "cancel_in_replay":
        from itertools import count

        from server.data_io.client import DataIOClient
        from server.services.nautilus_bridge.replay import shared_inputs

        monkeypatch.setattr(shared_inputs, "monotonic", count().__next__)
        original = DataIOClient.iter_parquet_handles

        def cancel_after_first_handle(self, *args, **kwargs):
            nonlocal handles_received
            for handle in original(self, *args, **kwargs):
                handles_received += 1
                if handles_received == 1:
                    repository.request_cancel(record.job_id, owner=record.owner, reason="test stream cancellation")
                yield handle

        monkeypatch.setattr(DataIOClient, "iter_parquet_handles", cancel_after_first_handle)

    assert isinstance(message, DispatchMessage)
    result = DispatchWorker(repository).execute(message, NautilusJobExecutor())
    terminal = repository.require(record.job_id)
    if profile.startswith("cancel_"):
        if profile == "cancel_in_replay":
            assert handles_received == 1
        assert result["status"] == terminal.status.value == "cancelled"
        assert not terminal.result_summary
        assert not repository.list_artifacts(job_id=record.job_id, owner=record.owner)
        assert not list((tmp_path / "artifacts").rglob("nautilus_receipt.json"))
        assert not list((tmp_path / "artifacts").rglob(".nautilus-catalogs-*"))
        return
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
        "nautilus_receipt.json", "portfolio_equity.json",
    }
    if profile == "historical_fees":
        from decimal import Decimal
        from server.jobs.artifacts import resolve_artifact_path

        fills = repository.load_artifact(job_id=record.job_id, name="fills.csv", owner=record.owner)
        with resolve_artifact_path(fills["relative_path"], expected_hash=fills["content_hash"]).open() as stream:
            rows = list(csv.DictReader(stream))
        assert rows
        for row in rows:
            fee, currency = row["commission"].split()
            rate = Decimal(contracts[row["instrument_id"]][0][2][0][1])
            assert Decimal(fee) == rate * Decimal(row["last_qty"])
            assert currency == "CNY"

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


def test_isolated_worker_receives_the_configured_catalog_budget(monkeypatch):
    from subprocess import check_output
    from sys import executable

    from tests.benchmarks.native_t_tl_job import isolated_worker_environment

    monkeypatch.setenv("TR_MAX_INPUT_BARS", "02000000")
    monkeypatch.setenv("TR_DATA_IO_SOCKET_PATH", "/production/data.sock")
    monkeypatch.setenv("FACTORTESTER_JOB_QUEUE", "production")
    environment = isolated_worker_environment()
    assert "TR_DATA_IO_SOCKET_PATH" not in environment
    assert "FACTORTESTER_JOB_QUEUE" not in environment
    output = check_output([
        executable, "-c",
        "from server.services.nautilus_bridge.catalog_plan import configured_catalog_bar_budget; "
        "print(configured_catalog_bar_budget())",
    ], env=environment, text=True)
    assert output.strip() == "2000000"


def test_t_tl_window_freezes_the_bundle_and_requests_both_catalog_roles(monkeypatch):
    from tests.benchmarks.native_t_tl_job import T_TL_SIGNAL_PATHS

    monkeypatch.setenv("TR_MAX_INPUT_BARS", "2000000")
    args = SimpleNamespace(
        t_tl_window=("2024-02-19T06:30:00Z", "2024-02-21T02:30:00Z"),
        complex_match=False, frozen_factors_file=None, family_mode="threshold",
        factor_mode="incremental", trading_start="2024-02-19T07:00:00Z", diagnostic_only=False,
    )
    job_spec, plan, _, _ = build_strategy_job(args, "isolated-acceptance")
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


@pytest.mark.parametrize("mode", ["precomputed", "incremental"])
@pytest.mark.parametrize("family", ["threshold", "threshold-quantile"])
def test_dispatch_stages_bound_local_t_tl_bundle(tmp_path, monkeypatch, mode, family):
    from scripts.data_dir import load_runtime_settings
    from sources.ContractLifecycle import lifecycle
    from sources.OpenCTP import client as openctp
    from tools.data.sqlite.db import connect_sqlite
    from tests.benchmarks.native_t_tl_job import verified_execution_instruments

    require_nautilus()
    for symbol in ("T", "TL"):
        if not (LOCAL_CNFUTURES_ROOT / "data_mink_product" / f"CFFEX_F_{symbol}_2403.parquet").is_file():
            pytest.skip("read-only local T/TL source unavailable")
    source_metadata = Path(load_runtime_settings()["sqlite_db_path"]).expanduser()
    if not source_metadata.is_file():
        pytest.skip("read-only local contract lifecycle metadata unavailable")
    # The normal suite isolates its metadata DB. This integration test opens
    # only the Local Bundle's lifecycle table via the read-only source API.
    monkeypatch.setattr(lifecycle, "CACHE_DB_PATH", source_metadata)
    # OpenCTP initializes its SQLite schema on reads. Seed its isolated test
    # cache with only the latest domestic Treasury contract specifications.
    table = openctp.SRC_CONTRACT_SPECS_TABLE
    with connect_sqlite(source_metadata, readonly=True) as source:
        schema = source.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (table,),
        ).fetchone()
        if schema is None:
            pytest.skip("read-only local Treasury contract specifications unavailable")
        specs = source.execute(
            f"SELECT * FROM {table} WHERE ExchangeID = 'CFFEX' AND ProductID IN ('T', 'TL')"
            f" AND snapshot_date = (SELECT max(snapshot_date) FROM {table})"
        ).fetchall()
    if not specs:
        pytest.skip("read-only local Treasury contract specifications unavailable")
    isolated_specs = tmp_path / "treasury-specs.sqlite"
    with connect_sqlite(isolated_specs) as target:
        target.execute(schema["sql"])
        placeholders = ", ".join("?" for _ in specs[0])
        target.executemany(f"INSERT INTO {table} VALUES ({placeholders})", specs)
    monkeypatch.setattr(openctp, "CACHE_DB_PATH", isolated_specs)
    monkeypatch.setattr(openctp, "sync_cnfutures_contract_specs_from_fee_parquet", lambda **_: None)
    # The actual staging child also needs the isolated test metadata.
    import subprocess
    from server.services.nautilus_bridge import catalog_stage_process

    launcher = """
import sys
from pathlib import Path
from sources.ContractLifecycle import lifecycle
from sources.OpenCTP import client as openctp
from server.services.nautilus_bridge.catalog_stage_process import _main

lifecycle.CACHE_DB_PATH = Path(sys.argv[1])
openctp.CACHE_DB_PATH = Path(sys.argv[2])
openctp.sync_cnfutures_contract_specs_from_fee_parquet = lambda **_: None
sys.exit(_main(*sys.argv[3:]))
"""
    popen = subprocess.Popen

    def start_with_isolated_metadata(argv, **kwargs):
        if argv[1:3] == ["-m", catalog_stage_process._MODULE]:
            argv = [argv[0], "-c", launcher, str(source_metadata), str(isolated_specs), *argv[3:]]
        return popen(argv, **kwargs)

    monkeypatch.setattr(catalog_stage_process.subprocess, "Popen", start_with_isolated_metadata)
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    monkeypatch.delenv("FACTORTESTER_COUCHDB_URL", raising=False)
    monkeypatch.delenv("TR_DATA_IO_SOCKET_PATH", raising=False)
    args = SimpleNamespace(
        t_tl_window=("2024-02-19T06:30:00Z", "2024-02-21T02:30:00Z"),
        complex_match=False, frozen_factors_file=None, family_mode=family,
        factor_mode=mode, trading_start="2024-02-19T07:00:00Z", diagnostic_only=False,
    )
    deployment = "bound-treasury-test"
    job_spec, plan, _, _ = build_strategy_job(args, deployment)
    if family == "threshold-quantile":
        frozen = job_spec["run_spec"]["configuration"]["shared"]["factors"]
        assert len(frozen) == 2
        assert all(row["alias"].endswith("$F:1m") for row in frozen)
    repository = JobRepository(tmp_path / "jobs.sqlite")
    record = repository.create(JobRecord(
        job_id=deployment, run_id=deployment, owner="alice",
        owner_issuer="https://identity.invalid/realms/acceptance",
        owner_subject="alice-acceptance", workspace_id=deployment,
        kind="backtest", status=JobStatus.SUBMITTED, deployment_id=deployment,
        service_port=8000, runner_path=NAUTILUS_BACKTEST_RUNNER_PATH,
        job_spec=job_spec, run_spec_hash=hash_run_spec(job_spec["run_spec"]),
        execution_plan=plan,
    ))
    repository.transition(record.job_id, JobStatus.PLANNING)
    repository.transition(record.job_id, JobStatus.QUEUED)
    message = DispatchOutbox(repository.db_path).get((record.job_id, record.attempt)).message
    DispatchWorker(repository).execute(message, NautilusJobExecutor())

    completed = repository.require(record.job_id)
    assert completed.status is JobStatus.SUCCEEDED, completed.error
    result = completed.result_summary
    assert result["factor_mode"] == mode
    if family == "threshold-quantile":
        slots = result["strategy_output_slots"]["Threshold-1"]
        assert len({slots["entry"], slots["exit"], slots["signal"]}) == 3
        assert result["rank_passes"] == 0
    assert result["warmup"]["performance_eligible"]
    assert result["orders"] > 0
    instruments = verified_execution_instruments(result, job_spec["execution_binding"])
    assert instruments == {"T2403.CFFEX", "T2406.CFFEX", "TL2403.CFFEX", "TL2406.CFFEX"}
    assert all(
        row["last_source_available_ns"] <= result["warmup"]["performance_end_ns"]
        for row in result["warmup"]["sources"].values()
    )
    from server.jobs.artifacts import resolve_artifact_path

    fills = repository.load_artifact(job_id=record.job_id, name="fills.csv", owner=record.owner)
    with resolve_artifact_path(fills["relative_path"], expected_hash=fills["content_hash"]).open() as stream:
        fill_rows = list(csv.DictReader(stream))
    assert fill_rows
    assert {row["instrument_id"] for row in fill_rows} <= instruments
    assert not list((tmp_path / "artifacts").rglob(".nautilus-catalogs-*"))
