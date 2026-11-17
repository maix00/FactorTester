"""Opt-in real Celery/RabbitMQ/native-strategy acceptance; localhost only.

Stages real T/TL Bundle inputs from the frozen Job.
Creates an isolated Job DB, worker process, queue and CouchDB database.
Report publication uses a dedicated localhost Keycloak realm and CouchDB.
The Worker and source reads use the ordinary execution path.
"""
from __future__ import annotations
import argparse
import base64
from contextlib import ExitStack, redirect_stdout
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import urllib.parse
import uuid



def localhost(url):
    if urllib.parse.urlparse(url).hostname not in {'127.0.0.1','localhost','::1'}:
        raise ValueError('acceptance endpoints must be dedicated localhost instances')
    return url


def checked_data_io_socket(path: Path) -> Path:
    from server.data_io.client import DataIOClient

    socket_path = path.resolve(strict=True)
    if not socket_path.is_socket() or not DataIOClient(socket_path, timeout=2).ping():
        raise ValueError("acceptance Data I/O socket is not ready")
    return socket_path


def _freeze_probe(source: str, parameters: dict | None = None) -> dict:
    from tests.server.test_factor_param_resolver import _frozen_probe

    return {**_frozen_probe(source, parameters), "source_kind": "transient", "source_code": source, "temporary": True}


def _quantile_probe_factors() -> tuple[dict, dict]:
    # The Local Bundle streams are already causally adjusted. These are the
    # close-to-close and open-to-open returns used by the full-window benchmark.
    source = """from tools.factors import FactorFamily
from tools.factors.adapters.alpha.columns import {column}
class VersionProbe(FactorFamily):
    @staticmethod
    def factor_expr():
        price = {column}
        return price / price.shift(1) - 1
"""
    return (
        _freeze_probe(source.format(column="CLOSE_RAW"), {"$F": "1m"}),
        _freeze_probe(source.format(column="OPEN_RAW"), {"$F": "1m"}),
    )


def build_strategy_job(args, source_topology: str = "acceptance-t-tl-source"):
    import pandas as pd

    from server.services.nautilus_bridge.version import (
        NAUTILUS_BACKTEST_CONTRACT_VERSION, NAUTILUS_BRIDGE_CONTRACT_VERSION,
    )
    from tests.benchmarks.native_t_tl_job import T_TL_SIGNAL_PATHS, source_binding

    # Resolve the actual embedded family, not a substituted expression/executor.
    source='''from tools.factors import FactorFamily
from tools.data.types import DataColumn
from tools.factors import ColumnRef
from tools.factors.adapters.alpha.signal_align import SignalAlign
class VersionProbe(FactorFamily):
    signal_freq = "30m"
    @staticmethod
    def factor_expr():
        return SignalAlign(ColumnRef(DataColumn.CLOSE).rolling('20m').mean(),'30m')
'''
    if args.complex_match:
        source=source.replace("from tools.factors.adapters.alpha.signal_align import SignalAlign", "from tools.factors.adapters.alpha.signal_align import SignalAlign\nfrom tools.factors import CURRENT,CANDIDATE,scope_bars,where")
        source=source.replace("return SignalAlign(ColumnRef(DataColumn.CLOSE).rolling('20m').mean(),'30m')", "price=ColumnRef(DataColumn.CLOSE)\n        formed=SignalAlign(price.rolling(2).mean(),'3m')\n        predicate=where(CURRENT>CANDIDATE,(CURRENT-CANDIDATE)>formed/100000,False)\n        return price.bar_distance(predicate,scope=scope_bars(120),lookback=60,default=60)")
    quantile_probe = args.family_mode == "threshold-quantile"
    if quantile_probe:
        if args.complex_match or args.frozen_factors_file:
            raise ValueError("the threshold-quantile diagnostic defines both of its factor inputs")
        frozen, exit_factor = _quantile_probe_factors()
        factors = [frozen, exit_factor]
    elif args.frozen_factors_file:
        if args.complex_match:
            raise ValueError("select frozen factors or complex probe, not both")
        frozen_input = json.loads(args.frozen_factors_file.read_text())
        factors = frozen_input["factors"]
        frozen = next(row for row in factors if row["ref"] == frozen_input["signal_ref"])
    else:
        frozen = _freeze_probe(source)
        factors = [frozen]
    data_start, data_end = (pd.Timestamp(value) for value in args.t_tl_window)
    if data_start.tz is None or data_end.tz is None or data_end <= data_start:
        raise ValueError("T/TL window requires ordered timezone-aware bounds")
    data_start, data_end = data_start.tz_convert("UTC"), data_end.tz_convert("UTC")
    # Both calculation modes replay the same installation identity. The queue,
    # Job deployment, report credentials and scratch directory are isolated per run.
    binding, adapter = source_binding(
        source_topology, start_ns=data_start.value, end_ns=data_end.value,
    )

    from tests.server.test_nautilus_bridge_config import _minimal_frozen
    from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
    from server.services.research_run_identity import NAUTILUS_RUN_SPEC_VERSION
    ids = {
        "group": ["Group-1", "Group-2"],
        "threshold": ["Threshold-1"],
        "threshold-quantile": ["Threshold-1"],
        "mixed": ["Group-1", "Group-2", "Threshold-1"],
    }[args.family_mode]
    scope = "product-group:treasuries"
    settings = _minimal_frozen(
        factor_mode=args.factor_mode,
        instrument_execution_policy=freeze_instrument_execution_policy(preset="basic").manifest(),
        start_utc=args.trading_start or data_start.isoformat(),
        end_utc=data_end.isoformat(),
        factor_warmup=(
            {"mode": "disabled", "diagnostic_only": True}
            if args.diagnostic_only else {"mode": "auto"}
        ),
        initial_capital_major="10000000",
        venues=[{
            "name": "CFFEX", "account_type": "MARGIN", "oms_type": "HEDGING",
            "starting_balances": ["10000000 CNY"], "base_currency": "CNY",
            "native_config": {"fee_model": {"type": "zero"}},
        }],
        strategy_venue_bindings=[
            {"strategy_id": identity, "venue_ids": ["CFFEX"], "product_scope_refs": [scope]}
            for identity in ids
        ],
    )
    if quantile_probe:
        settings["signal_schedule"] = {
            "frequency": "1d", "basepoint": "last", "scope_anchor": "end",
            "daily_basepoint": None, "end_session_skip": False,
        }
    run_spec = {
        "run_spec_version": NAUTILUS_RUN_SPEC_VERSION,
        "output_requests": [
            "backtest_report", "backtest_orders", "backtest_fills",
            "backtest_positions", "backtest_account", "backtest_portfolio_equity",
        ],
        "configuration": {
            "shared": {
                "factors": factors,
                "product_selections": {scope: {"paths": list(T_TL_SIGNAL_PATHS)}},
            },
            "analyses": {"backtest": {"execution": {
                "backend": "nautilus_trader",
                "contract_version": NAUTILUS_BACKTEST_CONTRACT_VERSION,
                "nautilus_contract": {"settings": settings},
            }}},
        },
    }
    roles = {"signal": {"ref": frozen["ref"]}}
    families = [
        {
            "strategy_id": f"Group-{index}", "kind": "cross_sectional_group",
            "parameters": {"split_count": 2, "group_index": index},
            "factor_roles": roles,
        }
        for index in (1, 2)
    ]
    threshold = 1 if args.frozen_factors_file else 2 if args.complex_match else 100
    parameters = {"entry_threshold": threshold, "exit_threshold": threshold - 1}
    threshold_roles = roles
    if quantile_probe:
        parameters = dict(
            entry_threshold=0.0, exit_threshold=0.0, side_mode="long_short",
            threshold_mode="cross_section_quantile", quantile_entry=0.8, quantile_exit=0.6,
        )
        threshold_roles = {**roles, "entry": roles["signal"], "exit": {"ref": exit_factor["ref"]}}
    families.append({
        "strategy_id": "Threshold-1", "kind": "threshold",
        "parameters": parameters,
        "factor_roles": threshold_roles,
    })
    families = [family for family in families if family["strategy_id"] in ids]
    job_spec = {"_owner": "alice", "run_spec": run_spec, "execution_binding": binding}
    from server.jobs.planning.research_execution import build_execution_plan
    from server.services.factor_inputs.frozen_records import unique_frozen_factor_records

    run_spec["configuration"]["shared"]["factors"] = unique_frozen_factor_records(factors)
    requirements = [item["requirement"] for item in binding["inputs"]]
    run_spec["data_requirements"] = requirements
    from server.services.factor_strategy_templates import factor_strategy_template

    backtest = run_spec["configuration"]["analyses"]["backtest"]
    bindings = []
    for family in families:
        template_ref = "nautilus-factor-strategy:" + family["kind"].replace("_", "-")
        template = factor_strategy_template(template_ref)
        assert template is not None
        bindings.append({
            "strategy_id": family["strategy_id"],
            "binding_id": f"diagnostic-binding:{family['strategy_id']}",
            "template_ref": template_ref,
            "revision_ref": template["revision_ref"],
            "product_group_ref": scope,
            "parameters": family["parameters"],
            "factor_bindings": {
                role: value["ref"] for role, value in family["factor_roles"].items()
            },
        })
    backtest["factor_strategy_bindings"] = bindings
    contract = backtest["execution"]["nautilus_contract"]
    contract.update(
        contract_version=NAUTILUS_BRIDGE_CONTRACT_VERSION, blockers=[],
        source_adapter={**adapter, "feed_kind": "bar"},
        report_analysis={"selection": "explicit"},
    )
    plan = build_execution_plan("backtest", job_spec)
    return job_spec, plan, frozen, ids


def _build_strategy_job_isolated(args):
    """Release the authoring import graph before entering the measured replay."""
    recipe = {
        "family_mode": args.family_mode,
        "complex_match": args.complex_match,
        "frozen_factors_file": str(args.frozen_factors_file.resolve()) if args.frozen_factors_file else None,
        "t_tl_window": args.t_tl_window,
        "factor_mode": args.factor_mode,
        "trading_start": args.trading_start,
        "diagnostic_only": args.diagnostic_only,
    }
    output = subprocess.check_output(
        [sys.executable, "-m", "tests.benchmarks.verify_native_celery_job", "--build-frozen-fixture"],
        input=json.dumps(recipe).encode(),
        timeout=args.timeout_seconds,
    )
    return json.loads(output)


def _build_fixture_from_stdin() -> None:
    fixture_args = argparse.Namespace(**json.load(sys.stdin))
    if fixture_args.frozen_factors_file is not None:
        fixture_args.frozen_factors_file = Path(fixture_args.frozen_factors_file)
    with redirect_stdout(sys.stderr):
        result = build_strategy_job(fixture_args)
    json.dump(result, sys.stdout, allow_nan=False)



def verify_replay_workload(result, *, minimum_bars: int, minimum_orders: int) -> None:
    for field, minimum in (("bars", minimum_bars), ("orders", minimum_orders)):
        observed = result.get(field)
        if type(observed) is not int or observed < minimum:
            raise AssertionError(
                f"native Job returned {observed!r} {field}; qualification requires at least {minimum}"
            )


def replay_comparison(run_spec, result, verification) -> dict:
    from server.jobs.assurance import canonical_hash

    same_run = deepcopy(run_spec)
    settings = same_run["configuration"]["analyses"]["backtest"]["execution"]["nautilus_contract"]["settings"]
    del settings["factor_mode"]
    return {
        "configuration_sha256": canonical_hash(same_run),
        "source_inputs_sha256": canonical_hash(result["source_inputs"]),
        "market_inputs_sha256": result["market_inputs_sha256"],
        "bars": result["bars"],
        "orders_sha256": verification.orders_sha256,
        "fills_sha256": verification.fills_sha256,
        "portfolio_equity_sha256": verification.portfolio_equity["sha256"],
    }


def verify_replay_comparison(reference: dict, comparison: dict, factor_mode: str) -> None:
    other_mode = {"precomputed": "incremental", "incremental": "precomputed"}[factor_mode]
    assert reference.get("status") == "succeeded" and reference.get("factor_mode") == other_mode, (
        "comparison requires a successful receipt from the other factor mode"
    )
    observed = dict(reference.get("execution_comparison") or {})
    # Early receipts already recorded the frozen Bar digest in the Job result.
    if "market_inputs_sha256" not in observed:
        observed["market_inputs_sha256"] = (reference.get("result") or {}).get("market_inputs_sha256")
    differences = [
        key for key, value in comparison.items()
        if value is None or observed.get(key) != value
    ]
    assert not differences, "native replay comparison differs: " + ", ".join(differences)


def main():
    with ExitStack() as cleanup:
        _verify_job(cleanup)


def _verify_job(cleanup: ExitStack):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--t-tl-window", nargs=2, required=True, metavar=("START", "END"),
                        help="stage the bound Local Bundle T/TL sources within this UTC window")
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--broker',type=localhost,required=True)
    parser.add_argument('--couch-url',type=localhost,required=True)
    parser.add_argument('--credentials-file', type=Path, required=True,
                        help="fixture credentials and local Keycloak realm/client/owner binding")
    parser.add_argument('--expect-warmup-failure',action='store_true',help='verify insufficient history fails before producing reports')
    parser.add_argument('--trading-start',help='formal start; earlier catalog Bars are warmup only')
    parser.add_argument('--diagnostic-only',action='store_true',help='explicitly disable warmup; no formal performance')
    parser.add_argument('--frozen-factors-file',type=Path,help='use actual frozen nested family records instead of the probe')
    parser.add_argument('--complex-match',action='store_true',help='exercise nested SignalAlign/Where and partitioned Rust search')
    parser.add_argument('--family-mode',choices=['mixed','group','threshold','threshold-quantile'],default='mixed')
    parser.add_argument("--factor-mode", choices=("incremental", "precomputed"), default="precomputed")
    parser.add_argument("--data-io-socket", type=Path, help="isolated host-local Data I/O socket")
    parser.add_argument("--cgroup-memory-mib", type=int, help="verify a Linux v2 cgroup hard limit")
    parser.add_argument("--worker-cgroup", type=Path, help="preconfigured cgroup v2 for the Worker tree only")
    parser.add_argument("--minimum-bars", type=int, default=1, help="minimum completed native replay Bar count")
    parser.add_argument("--minimum-orders", type=int, default=1, help="minimum completed native order count")
    parser.add_argument("--compare-receipt", type=Path, help="check an equivalent Job from the other factor mode")
    parser.add_argument("--timeout-seconds", type=int, default=300)
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be positive")
    if args.minimum_bars < 1 or args.minimum_orders < 1:
        parser.error("--minimum-bars and --minimum-orders must be positive")
    if args.worker_cgroup is not None and args.cgroup_memory_mib is None:
        parser.error("--worker-cgroup requires --cgroup-memory-mib")
    if args.compare_receipt is not None and args.expect_warmup_failure:
        parser.error("--compare-receipt requires a successful run")
    reference = json.loads(args.compare_receipt.read_text()) if args.compare_receipt is not None else None
    budget = None
    if args.cgroup_memory_mib is not None:
        from tests.benchmarks.native_worker_cgroup import WorkerCgroupBudget

        if args.cgroup_memory_mib <= 0:
            parser.error("--cgroup-memory-mib must be positive")
        try:
            budget = WorkerCgroupBudget.start(
                args.cgroup_memory_mib * 1024**2, worker_group=args.worker_cgroup,
            )
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    socket_path = None
    if args.data_io_socket is not None:
        try:
            socket_path = checked_data_io_socket(args.data_io_socket)
        except (OSError, ValueError, RuntimeError) as exc:
            parser.error(str(exc))
    from tests.benchmarks.native_t_tl_job import isolated_worker_environment

    env = isolated_worker_environment()
    if args.minimum_bars > int(env["TR_MAX_INPUT_BARS"]):
        parser.error("--minimum-bars exceeds TR_MAX_INPUT_BARS")
    credentials = json.loads(args.credentials_file.read_text())
    try:
        identity = credentials["identity"]
        owner_issuer = localhost(identity["issuer"])
        client_id = identity["client_id"]
        admin_client_id = identity["admin_client_id"]
        owner_subject = str(uuid.UUID(identity["owner_subject"]))
        secret_file = Path(identity["client_secret_file"]).resolve(strict=True)
        admin_secret_file = Path(identity["admin_client_secret_file"]).resolve(strict=True)
        if not (
            client_id and admin_client_id and client_id != admin_client_id
            and secret_file != admin_secret_file
            and secret_file.is_file() and admin_secret_file.is_file()
        ):
            raise ValueError("missing Keycloak client identity or credential file")
    except (argparse.ArgumentTypeError, KeyError, OSError, TypeError, ValueError) as exc:
        parser.error(f"invalid isolated Keycloak fixture binding: {exc}")
    env.update(
        TR_USER_OIDC_ISSUER=owner_issuer,
        TR_USER_OIDC_CLIENT_ID=client_id,
        TR_USER_OIDC_CLIENT_SECRET_FILE=str(secret_file),
        TRADERESEARCH_KEYCLOAK_ADMIN_CLIENT_ID=admin_client_id,
        TRADERESEARCH_KEYCLOAK_ADMIN_CLIENT_SECRET_FILE=str(admin_secret_file),
    )
    args.root.mkdir(parents=True, exist_ok=False)
    token = base64.b64encode(f"{credentials['username']}:{credentials['password']}".encode()).decode()

    def open_response(method, path, data=None):
        request = urllib.request.Request(
            args.couch_url.rstrip("/") + path,
            data=data, method=method, headers={"Authorization": "Basic " + token},
        )
        return urllib.request.urlopen(request, timeout=10)

    def request(method, path, data=None):
        with open_response(method, path, data) as response:
            return json.load(response)

    deployment='acceptance-'+uuid.uuid4().hex[:12];database=deployment.replace('-','_')
    job_spec, plan, frozen, ids = _build_strategy_job_isolated(args)
    request('PUT','/'+database)
    cleanup.callback(request, "DELETE", "/" + database)
    queue = f'tr.{deployment}'
    env.update(FACTORTESTER_BROKER_URL=args.broker,FACTORTESTER_JOB_QUEUE=queue,
        FACTORTESTER_DEPLOYMENT_ID=deployment,FACTORTESTER_SERVICE_PORT='8000',
        FACTORTESTER_JOB_DB=str((args.root/'jobs.sqlite').resolve()),
        GTHT_JOB_ARTIFACT_ROOT=str((args.root/'artifacts').resolve()),
        FACTORTESTER_COUCHDB_URL=args.couch_url,FACTORTESTER_COUCHDB_DB=database,
        FACTORTESTER_COUCHDB_USER=credentials['username'],FACTORTESTER_COUCHDB_PASSWORD=credentials['password'])
    if socket_path is not None:
        env["TR_DATA_IO_SOCKET_PATH"] = str(socket_path)
    run_spec = job_spec["run_spec"]
    from server.jobs.models import JobRecord
    from server.jobs.states import JobStatus
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.assurance import canonical_hash
    from server.services.research_run_identity import hash_run_spec
    from server.jobs.dispatch.contract import DispatchMessage
    from server.jobs.dispatch.celery_app import create_app,TASK_NAME
    repo=JobRepository(env['FACTORTESTER_JOB_DB']);job_id=deployment+'-native'
    record=JobRecord(job_id=job_id,run_id=deployment+'-run',owner='alice',workspace_id=deployment,
        kind='backtest',status=JobStatus.SUBMITTED,deployment_id=deployment,service_port=8000,
        owner_issuer=owner_issuer, owner_subject=owner_subject,
        runner_path='server.services.nautilus_bridge.job_executor:execute_nautilus_job',retention_mode='full',
        job_spec=job_spec,job_spec_hash=canonical_hash(job_spec),run_spec_hash=hash_run_spec(run_spec),
        execution_plan=plan,execution_plan_hash=canonical_hash(plan))
    record=repo.create(record);repo.transition(job_id,JobStatus.PLANNING);repo.transition(job_id,JobStatus.QUEUED)
    app=create_app(broker_url=args.broker,queue=queue,target_deployment=deployment,target_port=8000)
    started=time.perf_counter();sampled_rss=[]
    pool = "prefork" if budget is not None else "solo"
    verified_children = set()
    worker_command = [
        sys.executable, "-m", "celery", "-A", "server.jobs.dispatch.worker_app:app", "worker",
        f"--pool={pool}", "--concurrency=1", "--prefetch-multiplier=1",
        "--loglevel=INFO", "--without-gossip", "--without-mingle", "--without-heartbeat",
    ]
    if args.worker_cgroup is not None:
        worker_command = [
            sys.executable, "-m", "tests.benchmarks.native_worker_cgroup",
            "--join", str(budget.directory), *worker_command,
        ]
    with (args.root / "worker.log").open("w") as log:
        worker = subprocess.Popen(worker_command, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            if budget and args.worker_cgroup is None:
                budget.verify_worker(worker.pid)
            message=DispatchMessage(job_id,1,deployment,record.run_spec_hash,record.job_spec_hash,8000)
            task=app.send_task(TASK_NAME,args=[message.to_dict()])
            deadline = time.monotonic() + args.timeout_seconds
            while time.monotonic()<deadline:
                if budget is not None:
                    budget.verify_no_oom()
                current=repo.require(job_id)
                execution_pid = current.worker_pid
                if budget is not None and execution_pid and execution_pid not in verified_children:
                    if execution_pid == worker.pid:
                        raise AssertionError("the Job executed in the parent instead of a prefork child")
                    try:
                        budget.verify_worker(worker.pid)
                        budget.verify_worker(execution_pid, parent_pid=worker.pid)
                    except FileNotFoundError:
                        # Celery may already have recycled this child. Require
                        # live evidence from a prior observation at completion.
                        pass
                    else:
                        verified_children.add(execution_pid)
                if current.status in {JobStatus.SUCCEEDED,JobStatus.FAILED,JobStatus.CANCELLED}:break
                if worker.poll() is not None:raise RuntimeError('worker exited; inspect isolated worker.log')
                sample = subprocess.run(
                    ["ps", "-o", "rss=", "-p", str(execution_pid or worker.pid)],
                    capture_output=True, text=True,
                )
                if sample.returncode == 0 and sample.stdout.strip():
                    sampled_rss.append(int(sample.stdout.strip()) * 1024)
                time.sleep(.2)
            if current.status in {JobStatus.SUCCEEDED, JobStatus.FAILED}:
                if budget is not None:
                    if current.worker_pid not in verified_children:
                        raise AssertionError("terminal Job has no verified live prefork child in the measured cgroup")
                elif current.worker_pid != worker.pid:
                    raise AssertionError("terminal Job did not run in the isolated solo worker")
            cgroup_memory = budget.verify() if budget else None
            if args.expect_warmup_failure:
                assert current.status is JobStatus.FAILED and 'warmup' in str(current.error)
                assert not (current.result_summary or {}).get('report_ref')
                receipt={'status':current.status.value,'expected_failure':'insufficient_warmup',
                    'job_id':job_id,'error':current.error,'seconds':time.perf_counter()-started,
                    'signal_ref':frozen['ref'],'no_formal_report':True, 'cgroup_memory':cgroup_memory, 'worker_pool':pool}
                (args.root/'receipt.json').write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt));return
            if current.status is not JobStatus.SUCCEEDED:raise AssertionError(f'Job {current.status}: {current.error}')
            result=current.result_summary
            assert result['factor_actors']==1 and result['python_factor_bar_callbacks']==0
            assert result["factor_mode"] == args.factor_mode
            expected_transport = "shared" if socket_path is not None else "catalog"
            assert result["input_transport"] == expected_transport
            if args.factor_mode == "precomputed":
                assert result["factor_precompute_replay"]["input_transport"] == expected_transport
            if args.complex_match:
                assert result['factor_plan_nodes']==5
                assert {slots['signal'] for slots in result['strategy_output_slots'].values()}=={0}
            from tests.benchmarks.native_t_tl_job import verified_execution_instruments

            execution_instruments = verified_execution_instruments(result, job_spec["execution_binding"])
            publications = result["strategy_publications"]
            assert len(publications) == len(ids) and all(count > 0 for count in publications)
            assert (result["rank_passes"] == 0) == (args.family_mode in {"threshold", "threshold-quantile"})
            verify_replay_workload(
                result, minimum_bars=args.minimum_bars, minimum_orders=args.minimum_orders,
            )
            ref=result.get('report_ref');assert ref,'successful Job must publish its report'
            report=request('GET','/'+database+'/'+urllib.parse.quote(ref,safe=':'))
            (args.root/'couch-report.json').write_text(json.dumps(report,indent=2))
            assert report['job_id']==job_id and report['owner']=='alice'
            from tests.benchmarks.native_report_verification import verify_report_attachments

            report_path = "/" + database + "/" + urllib.parse.quote(ref, safe=":")
            def open_attachment(stored):
                return open_response("GET", report_path + "/" + urllib.parse.quote(stored, safe=""))

            warmup = result.get("warmup") or {}
            final_trading_end_ns = {
                session["instrument_id"]: session["trading_end_ns"]
                for session in result.get("final_trading_sessions", ())
            }
            verification = verify_report_attachments(
                report["attachments"], result, open_attachment,
                minimum_fill_ns=(
                    warmup["trading_start_ns"] if warmup.get("performance_eligible") else None
                ),
                allowed_fill_instruments=execution_instruments,
                final_trading_end_ns=final_trading_end_ns,
                compare_orders=True,
                compare_fills=True,
                require_portfolio_equity=True,
                receipt_sha256=repo.load_artifact(
                    job_id=job_id, name="nautilus_receipt.json", owner="alice",
                )["content_hash"],
            )
            if budget:
                cgroup_memory = budget.verify()
            data_window = plan["run_window"]
            comparison = replay_comparison(run_spec, result, verification)
            receipt={'data_start_utc':data_window['start'],'data_end_utc':data_window['end'],
                'input_kind':'local_t_tl_bundle','signal_ref':frozen['ref'],'signal_alias':frozen['alias'],'complex_match':args.complex_match,'family_mode':args.family_mode,'job_id':job_id,'task_id':task.id,'status':current.status.value,'seconds':time.perf_counter()-started,
                'sampled_worker_rss_max_bytes':max(sampled_rss,default=0),'worker_pid':worker.pid,'worker_pool':pool,'terminal_worker_pid':current.worker_pid,'result':result,
                "minimum_bars": args.minimum_bars, "minimum_orders": args.minimum_orders,
                "controller_outside_worker_cgroup": args.worker_cgroup is not None,
                "factor_mode": args.factor_mode,
                "execution_comparison": comparison,
                "portfolio_equity": verification.portfolio_equity,
                'closed_positions':verification.closed_positions,'cgroup_memory':cgroup_memory,'verified_attachments':sorted(report['attachments']),
                'limits':'local isolated execution of frozen plan; authoring/planning HTTP and production deployment not covered'}
            if reference is not None:
                verify_replay_comparison(reference, comparison, args.factor_mode)
            (args.root/'receipt.json').write_text(json.dumps(receipt,indent=2))
            print(json.dumps(receipt))
        finally:
            worker.terminate()
            try:worker.wait(timeout=15)
            except subprocess.TimeoutExpired:worker.kill();worker.wait()
            if budget:
                (args.root / "cgroup-memory.json").write_text(json.dumps(budget.receipt(), indent=2))
            # Only this invocation's unique queue; keep Job DB/report receipts for inspection.
            app.amqp.queues.select([app.conf.task_default_queue])
            with app.connection_for_write() as connection:
                connection.default_channel.queue_delete(app.conf.task_default_queue)


if __name__ == "__main__":
    if sys.argv[1:] == ["--build-frozen-fixture"]:
        _build_fixture_from_stdin()
    else:
        main()
