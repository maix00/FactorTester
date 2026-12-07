"""Exercise the frozen strategy used by the isolated real-worker verifier."""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass, replace
from datetime import timedelta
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
from tests.nautilus_strategy_job_fixture import (
    assert_official_settlement_ledgers, use_routed_test_catalogs,
)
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


@pytest.fixture
def treasury_fee_history():
    from scripts.data_dir import load_runtime_settings
    from server.services.nautilus_bridge.trading_fields import (
        HistoricalTradingFieldBinding, bind_trading_field_source,
    )
    from tests.nautilus_source_fixture import resolved_contract_minute_source
    from tools.data.field_history import HISTORICAL_FIELD_TABLE, load_market_rule_field_provider
    from tools.data.sqlite.db import connect_sqlite

    database = Path(load_runtime_settings()["sqlite_db_path"]).expanduser()
    if not database.is_file():
        pytest.skip("local CFFEX historical notices unavailable")
    resolved = resolved_contract_minute_source()
    member = resolved.member
    provider_ref = member.trading_field_provider_ref
    source = bind_trading_field_source(replace(
        resolved, bundle_related_members=tuple(member.trading_field_related_members),
    ))
    with connect_sqlite(database, readonly=True) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (HISTORICAL_FIELD_TABLE,)).fetchone() is None:
            pytest.skip("local CFFEX historical notices unavailable")
        frame = pd.read_sql_query(
            f"SELECT * FROM {HISTORICAL_FIELD_TABLE} "
            "WHERE instrument IN ('T', 'TL') OR (instrument = '*' AND exchange = 'CFFEX')",
            db,
        )
    if not {"T", "TL"} <= set(frame["instrument"]):
        pytest.skip("local CFFEX historical notices unavailable")
    provider = load_market_rule_field_provider(frame=frame, include_openctp_latest=False)
    return HistoricalTradingFieldBinding(source, provider_ref, member.trading_field_effective_clock, provider)


@pytest.mark.parametrize(("profile", "mode", "transport"), [
    ("baseline", "precomputed", "catalog"),
    ("bar_volume", "precomputed", "catalog"),
    ("historical_fees", "precomputed", "catalog"),
    ("historical_fees", "incremental", "catalog"),
    ("historical_notices", "precomputed", "catalog"),
    ("historical_notices", "incremental", "catalog"),
    ("bound_historical_notices", "precomputed", "catalog"),
    ("bound_fee_drift", "incremental", "catalog"),
    ("historical_margin", "incremental", "catalog"),
    ("historical_margin", "precomputed", "socket"),
    ("settlement", "precomputed", "socket"),
    ("settlement", "incremental", "catalog"),
    ("settlement_clock_drift", "incremental", "catalog"),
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
    uses_bound_fees = profile in {"bound_historical_notices", "bound_fee_drift"}
    uses_notices = uses_bound_fees or profile == "historical_notices"
    fee_history = request.getfixturevalue("treasury_fee_history") if uses_notices else None
    source_identity = {"bundle_id": "Local", "member_id": fee_history.source.member_key} if fee_history else {}
    if uses_bound_fees:
        from tests.benchmarks.native_t_tl_job import source_binding
        from tools.data import field_history
        from traderesearch_data.execution import BundleInstallation

        initial, _ = source_binding("acceptance-unit", start_ns=1, end_ns=2)
        installation = BundleInstallation(**initial["inputs"][0]["offer"]["installation"])
        source_identity.update(
            bundle_version=installation.bundle_version, bundle_fingerprint=installation.bundle_fingerprint,
            source_manager_id=installation.authority, source_node_id=installation.node_id,
            source_installation_ref=installation.installation_ref,
        )

        def fixture_history(*, include_openctp_latest, transaction_fee_source, **_snapshot):
            assert include_openctp_latest is False and transaction_fee_source == "exchange"
            return fee_history.provider

        monkeypatch.setattr(field_history, "load_market_rule_field_provider", fixture_history)
    for code, month in (("T", "2403"), ("TL", "2406")):
        folder = tmp_path / code
        folder.mkdir()
        if profile in {"settlement", "settlement_clock_drift"}:
            from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

            source, official, options, _price = real_settlement_catalog_input(code, month)
            instrument_id = f"{code}{month}.CFFEX"
            contract_uid = options["contract_uid"]
            settlement_inputs[instrument_id] = official.freeze_pin(
                instrument_id=instrument_id, contract_uid=contract_uid,
                start_ns=options["start_ns"], end_ns=options["end_ns"],
            )
            rule_ref = official.rule_set_ref
            settlement_input = official
            if profile == "settlement_clock_drift" and code == "T":
                day, = official.trading_days
                start, close = official.session_for_day(contract_uid, day)
                changed_close = close + timedelta(seconds=1)
                changed_rule = replace(
                    official.rule_for_day(contract_uid, day), close_time=changed_close.time(),
                )
                settlement_input = replace(
                    official,
                    rule_for_day=lambda _uid, _day: changed_rule,
                    session_for_day=lambda _uid, _day: (start, changed_close),
                )
                options = {**options, "end_ns": options["end_ns"] + 1_000_000_000}
            catalog_dir = folder / "catalog"
            receipt = stage_contract_minute_catalog(
                source, catalog_dir, settlement_input=settlement_input, **options,
            )
            assert receipt.instrument_id == instrument_id
        else:
            catalog_dir = stage_real_contract_catalog(
                folder, code=code, month=month, count=64, **source_identity,
            ).catalog_dir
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
    assert "groups" not in backtest
    assert "strategy_plan" not in job_spec["run_spec"]
    assert {row["role"] for row in plan["resolved"]["catalog_staging"]} == {"execution", "signal"}
    assert all(row["strategy_ids"] == ["Threshold-1"] for row in plan["resolved"]["catalog_staging"])
    settings = backtest["execution"]["nautilus_contract"]["settings"]
    settings["venues"][0]["native_config"]["liquidity_consumption"] = profile == "bar_volume"
    if uses_notices or profile == "historical_fees":
        from server.services.nautilus_bridge.historical_fees import (
            native_fee_schedule_payload, native_fee_schedule_ref,
        )

        venue = settings["venues"][0]
        if fee_history:
            from server.services.nautilus_bridge.catalog_fees import freeze_catalog_fee_schedule

            rules_by_contract = {
                row["instrument_id"]: freeze_catalog_fee_schedule(binding=fee_history, receipt=row)
                for row in catalog_receipts
            }
            contracts = native_fee_schedule_payload(rules_by_contract)
        else:
            contracts = {
                row["instrument_id"]: [[
                    row["first_event_ns"] - 60_000_000_000, "10000",
                    [["0", rate]] * 3,
                ]]
                for row, rate in zip(catalog_receipts, ("6", "9"), strict=True)
            }
        fee_ref = native_fee_schedule_ref(contracts)
        if profile == "bound_fee_drift":
            fee_ref = "fee-schedule:sha256:" + "1" * 64
        venue["native_config"]["fee_model"] = {"type": "historical_schedule", "schedule_ref": fee_ref}
        if not uses_bound_fees:
            backtest["execution"]["nautilus_contract"]["historical_fee_schedules"] = {
                venue["name"]: contracts,
            }
        else:
            from copy import deepcopy
            from server.jobs.planning.research_execution import build_execution_plan

            plan = build_execution_plan("backtest", job_spec)
            portable_requirements = deepcopy(job_spec["run_spec"]["data_requirements"])
            portable_binding = deepcopy(job_spec["execution_binding"])
    if profile == "historical_margin":
        source = catalog_receipts[0]
        change_ns = source["first_available_ns"] + 45 * 60_000_000_000
        backtest["execution"]["nautilus_contract"]["historical_margin_schedules"] = {
            source["instrument_id"]: [
                [source["session_summaries"][0]["start_ns"], "0.02", "0.02"],
                [change_ns, "0.04", "0.04"],
            ],
        }
    if settlement_inputs:
        from server.services.nautilus_bridge.config import freeze_instrument_execution_policy

        from server.jobs.planning.research_execution import build_execution_plan, verify_execution_plan
        from server.manager.services import execution_settlement
        from server.modules.nautilus_workbench import execution_nodes

        settings["instrument_execution_policy"] = freeze_instrument_execution_policy(
            preset="custom", cost_basis_instrument_overrides={"T2403.CFFEX": "FIFO"},
        ).manifest()
        execution = backtest["execution"]
        execution["settings"] = dict(settings)
        execution["nautilus_contract"].update(
            blockers=[{"path": "instrument_execution_policy.daily_settlement"}],
            fields=[{"path": "instrument_execution_policy.daily_settlement", "status": "unsupported"}],
        )
        run_spec = job_spec["run_spec"]
        prepared = {**job_spec, "frozen_configuration": {"payload": run_spec["configuration"]}}
        binding = job_spec["execution_binding"]

        def fixture_settlement_plan(service, *, principal, binding, start_ns, end_ns, history_requirement):
            assert principal == "alice"
            assert history_requirement is None
            assert [row["requirement"]["product_ref"] for row in binding["inputs"]] == [
                row["product_ref"] for row in run_spec["data_requirements"]
            ]
            assert start_ns == pd.Timestamp(settings["start_utc"]).value
            assert end_ns == pd.Timestamp(settings["end_utc"]).value
            return {"rule_set_ref": rule_ref, "settlement_inputs": settlement_inputs}

        monkeypatch.setattr(execution_settlement, "_read_bound_plan", fixture_settlement_plan)
        monkeypatch.setattr(execution_nodes, "node_service", lambda: None)
        execution_settlement.freeze_bound_settlement(prepared, principal="alice")
        assert job_spec["execution_binding"] == binding
        plan = build_execution_plan("backtest", job_spec)
        verify_execution_plan("backtest", {**job_spec, "execution_plan": plan})
        assert plan["resolved"]["run_spec_sha256"] == hash_run_spec(run_spec)
        assert "settlement_inputs" not in plan
        changed_run = {
            **run_spec, "settlement_inputs": {key: None for key in settlement_inputs},
        }
        with pytest.raises(RuntimeError, match="execution inputs changed"):
            verify_execution_plan("backtest", {
                **job_spec, "run_spec": changed_run, "execution_plan": plan,
            })
        expected_bars = sum(receipt["selected_count"] for receipt in catalog_receipts)
    use_routed_test_catalogs(
        job_spec, plan, catalog_dirs, monkeypatch,
    )
    if uses_bound_fees:
        job_spec["run_spec"]["data_requirements"] = portable_requirements
        job_spec["execution_binding"] = portable_binding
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
    if profile == "bound_fee_drift":
        assert result["status"] == "failed" and "differs from the frozen ref" in terminal.error["message"]
        assert not repository.list_artifacts(job_id=record.job_id, owner=record.owner)
        return
    if profile == "settlement_clock_drift":
        assert result["status"] == "failed", terminal.error
        assert "settlement catalog differs from its frozen input" in terminal.error["message"]
        assert not terminal.result_summary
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
    if profile == "settlement":
        assert_official_settlement_ledgers(repository, record, catalog_receipts)
    if profile == "historical_margin":
        from decimal import Decimal
        from server.jobs.artifacts import resolve_artifact_path

        events = terminal.result_summary["additional_inputs"]
        assert events == [{
            "type_name": "FuturesContract", "count": 1,
            "first_available_ns": change_ns, "last_available_ns": change_ns,
            "product_refs": [], "columns": [], "identity": {"instrument_id": source["instrument_id"]},
        }]
        account = repository.load_artifact(job_id=record.job_id, name="account.csv", owner=record.owner)
        with resolve_artifact_path(account["relative_path"], expected_hash=account["content_hash"]).open() as stream:
            balances = [(pd.Timestamp(row[""]).value, Decimal(row["locked"])) for row in csv.DictReader(stream)]
        before = [locked for time, locked in balances if time < change_ns]
        at_change = [locked for time, locked in balances if time == change_ns]
        assert before[-1] > 0 and at_change[-1] > before[-1]
    if uses_notices or profile == "historical_fees":
        from decimal import Decimal
        from server.jobs.artifacts import resolve_artifact_path

        fills = repository.load_artifact(job_id=record.job_id, name="fills.csv", owner=record.owner)
        with resolve_artifact_path(fills["relative_path"], expected_hash=fills["content_hash"]).open() as stream:
            rows = list(csv.DictReader(stream))
        assert {row["instrument_id"] for row in rows} == set(contracts)
        positions = {}
        for row in sorted(rows, key=lambda item: pd.Timestamp(item["ts_event"])):
            fee, currency = row["commission"].split()
            instrument = row["instrument_id"]
            quantity = Decimal(row["last_qty"])
            if fee_history:
                # All fixture fills are on a single trading day. Independently
                # derive open/close-today lots from the actual fill sequence.
                assert pd.Timestamp(row["ts_event"]).tz_convert("Asia/Shanghai").date().isoformat() == "2024-01-02"
                from tests.nautilus_fee_reference import reference_commission

                signed = quantity if row["order_side"] == "BUY" else -quantity
                previous = positions.get(instrument, Decimal(0))
                closing = min(quantity, abs(previous)) if previous * signed < 0 else Decimal(0)
                positions[instrument] = previous + signed
                rule, = rules_by_contract[instrument]
                price = Decimal(row["last_px"])
                expected = (reference_commission(rule, "open", quantity - closing, price)
                            + reference_commission(rule, "close_today", closing, price))
            else:
                expected = Decimal(contracts[instrument][0][2][0][1]) * quantity
            assert Decimal(fee) == expected.quantize(Decimal("0.01"))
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


@pytest.mark.parametrize("mode,family,settlement", [
    (mode, family, False)
    for mode in ("precomputed", "incremental")
    for family in ("threshold", "threshold-quantile", "mixed")
] + [
    ("incremental", "threshold", True),
    ("precomputed", "threshold", True),
    ("incremental", "threshold", "expiry"),
    ("precomputed", "threshold", "expiry"),
])
def test_dispatch_stages_bound_local_t_tl_bundle(tmp_path, monkeypatch, mode, family, settlement):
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
    expiry = settlement == "expiry"
    end = "2024-03-08T07:30:00Z" if expiry else "2024-02-21T02:30:00Z"
    args = SimpleNamespace(
        t_tl_window=("2024-02-19T06:30:00Z", end),
        complex_match=False, frozen_factors_file=None, family_mode=family,
        factor_mode=mode, trading_start="2024-02-19T07:00:00Z", diagnostic_only=False,
    )
    deployment = "bound-treasury-test"
    job_spec, plan, _, strategy_ids = build_strategy_job(args, deployment)
    if settlement:
        from datetime import date, timedelta
        from server.jobs.dispatch.node_settlement import read_settlement_plan
        from server.jobs.dispatch.node_service import target_route
        from server.jobs.planning.research_execution import build_execution_plan
        from server.manager.services import execution_settlement
        from server.modules.nautilus_workbench import execution_nodes
        from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
        from sources.LocalCNFutures import ROLLER_INFO_PATH, TERM_STRUCTURE_PATH
        from tests.sources.test_local_cnfutures_settlement import treasury_calendars, write_rule_snapshot

        artifacts = tmp_path / "local-source"
        artifacts.mkdir()
        for source in (Path(ROLLER_INFO_PATH), Path(TERM_STRUCTURE_PATH)):
            (artifacts / source.name).symlink_to(source.resolve(strict=True))
        first_day = date(2024, 2, 19)
        final_day = date.fromisoformat(end[:10])
        days = tuple(
            day for offset in range((final_day - first_day).days + 1)
            if (day := first_day + timedelta(days=offset)).weekday() < 5
        )
        calendars = treasury_calendars(days)
        if expiry:
            for product, calendar in calendars.items():
                for session in calendar["sessions"]:
                    session["available_at"] = session["close"]
                # Exercise a later publication on the final day; this frozen
                # fixture does not attest the historical publication time.
                root = product.split(".")[0]
                final = calendar["sessions"][-1]
                calendar["contract_sessions"] = {f"CFFEX|F|{root}|2403": [{
                    **final,
                    "close": final["close"].replace("T15:15:", "T11:30:"),
                    "available_at": final["close"].replace("T15:15:", "T15:20:"),
                }]}
        calendar_ref, _ = write_rule_snapshot(artifacts, monkeypatch, calendars, version=2 if expiry else 1)
        run_spec = job_spec["run_spec"]
        execution = run_spec["configuration"]["analyses"]["backtest"]["execution"]
        contract = execution["nautilus_contract"]
        settings = contract["settings"]
        settings["instrument_execution_policy"] = freeze_instrument_execution_policy(preset="custom").manifest()
        execution["settings"] = dict(settings)
        contract["fields"] = []
        binding = job_spec["execution_binding"]
        binding["target"].update(service_id="tests", deployment_ref="fixture", test_types=["backtest"])
        binding["route_id"] = target_route(binding["target"])
        descriptor = {"target": binding["target"], "offers": [row["offer"] for row in binding["inputs"]]}

        def node_plan(_service, *, principal, binding, start_ns, end_ns, history_requirement):
            assert history_requirement is not None
            return read_settlement_plan(descriptor, principal=principal, payload={
                "principal": principal, "route_id": binding["route_id"],
                "start_ns": start_ns, "end_ns": end_ns,
                "history_requirement": history_requirement,
                "inputs": [{
                    "requirement": row["requirement"], "source_ref": row["source_ref"],
                    "installation": row["offer"]["installation"],
                } for row in binding["inputs"]],
            })["plan"]

        monkeypatch.setattr(execution_nodes, "node_service", lambda: None)
        monkeypatch.setattr(execution_settlement, "_read_bound_plan", node_plan)
        execution_settlement.freeze_bound_settlement(
            {**job_spec, "frozen_configuration": {"payload": run_spec["configuration"]}},
            principal="alice",
        )
        assert settings["instrument_execution_policy"]["settlement_rule_set_ref"] == calendar_ref
        assert set(run_spec["settlement_inputs"]) == {
            "T2403.CFFEX", "T2406.CFFEX", "TL2403.CFFEX", "TL2406.CFFEX",
        }
        plan = build_execution_plan("backtest", job_spec)
    if family == "mixed":
        from server.jobs.planning.research_execution import build_execution_plan

        run_spec = job_spec["run_spec"]
        run_spec["analyses"] = ["backtest", "ic"]
        run_spec["output_requests"].append("ic_series")
        backtest = run_spec["configuration"]["analyses"]["backtest"]
        threshold = backtest["factor_strategy_bindings"].pop()
        assert threshold["strategy_id"] == "Threshold-1"
        backtest["groups"] = [{
            "id": threshold["strategy_id"], "product_scope_ref": threshold["product_group_ref"],
        }]
        run_spec["strategy_plan"] = [{
            "strategy_id": threshold["strategy_id"], "strategy_kind": "threshold",
            "parameters": threshold["parameters"],
            "requirements": {"factor_bindings": threshold["factor_bindings"]},
        }]
        plan = build_execution_plan("backtest", job_spec)
        assert [item["strategy_id"] for item in plan["strategy_families"]] == strategy_ids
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
    assert set(result["strategy_output_slots"]) == set(strategy_ids)
    if family == "threshold-quantile":
        slots = result["strategy_output_slots"]["Threshold-1"]
        assert len({slots["entry"], slots["exit"], slots["signal"]}) == 3
        assert result["rank_passes"] == 0
    if expiry:
        import pandas as pd

        final_close = pd.Timestamp("2024-03-08T03:30:00Z")
        expiring = {"T2403.CFFEX", "TL2403.CFFEX"}
        assert sorted(result["final_trading_sessions"], key=lambda row: row["instrument_id"]) == [
            {
                "contract_uid": f"CFFEX|F|{underlying}|2403",
                "instrument_id": f"{underlying}2403.CFFEX",
                "trading_end_ns": final_close.value,
            }
            for underlying in ("T", "TL")
        ]
        assert result["additional_events"] == 2
        assert result["settlements"] == 60
    elif settlement:
        assert result["settlements"] == 8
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
    if expiry:
        assert expiring <= {row["instrument_id"] for row in fill_rows}
        assert all(
            pd.Timestamp(row["ts_event"]) <= final_close
            for row in fill_rows if row["instrument_id"] in expiring
        )
    assert not list((tmp_path / "artifacts").rglob(".nautilus-catalogs-*"))
