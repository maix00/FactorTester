"""Opt-in real Celery/RabbitMQ/native-strategy acceptance; localhost only.

Stages real T/TL Bundle inputs or accepts an isolated pre-staged fixture.
Creates an isolated Job DB, worker process, queue and CouchDB database. No eager tasks, mock executor or source
registry writes. Broker/CouchDB must be dedicated test instances, not production.
"""
from __future__ import annotations
import argparse
import base64
import json
import os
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


def build_strategy_job(args, deployment):
    import pandas as pd

    from server.services.nautilus_bridge.version import (
        NAUTILUS_BACKTEST_CONTRACT_VERSION, NAUTILUS_BRIDGE_CONTRACT_VERSION,
    )
    from tests.benchmarks.native_t_tl_job import T_TL_SIGNAL_PATHS, source_binding

    window = getattr(args, "t_tl_window", None)
    # Resolve the actual embedded family, not a substituted expression/executor.
    from tests.server.test_factor_param_resolver import _frozen_probe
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
    frozen={**_frozen_probe(source),'source_kind':'transient','source_code':source,'temporary':True}
    factors=[frozen]
    if args.frozen_factors_file:
        if args.complex_match:raise ValueError('select frozen factors or complex probe, not both')
        frozen_input=json.loads(args.frozen_factors_file.read_text());factors=frozen_input['factors']
        frozen=next(row for row in factors if row['ref']==frozen_input['signal_ref'])
    catalogs = {}
    receipts = []
    if window:
        data_start, data_end = (pd.Timestamp(value) for value in window)
        if data_start.tz is None or data_end.tz is None or data_end <= data_start:
            raise ValueError("T/TL window requires ordered timezone-aware bounds")
        data_start, data_end = data_start.tz_convert("UTC"), data_end.tz_convert("UTC")
        binding, adapter = source_binding(deployment, start_ns=data_start.value, end_ns=data_end.value)
        paths = list(T_TL_SIGNAL_PATHS)
        manifest = {"input_kind": "local_t_tl_bundle"}
    else:
        manifest = json.loads(args.manifest.read_text())
        for item in manifest["products"]:
            folder = Path(item["catalog_path"]).resolve()
            if not folder.is_relative_to(args.manifest.parent.resolve()):
                raise ValueError("catalog escapes isolated fixture root")
            receipt = json.loads((folder / "factor_tester_catalog_receipt.json").read_text())
            receipts.append(receipt)
            catalogs[item["product"]] = {"catalog_dir": str(folder), "contract_uid": receipt["contract_uid"]}
        data_start = pd.Timestamp(min(row["first_available_ns"] for row in receipts), tz="UTC")
        data_end = pd.Timestamp(max(row["last_available_ns"] for row in receipts), tz="UTC")
        paths = [item["contract_uid"] for item in receipts]
        binding = {"target": {"manager_id": deployment, "node_id": deployment}}
        adapter = {}

    from tests.server.test_nautilus_bridge_config import _minimal_frozen
    from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
    from server.services.research_run_identity import NAUTILUS_RUN_SPEC_VERSION
    ids = {
        "group": ["Group-1", "Group-2"],
        "threshold": ["Threshold-1"],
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
    run_spec = {
        "run_spec_version": NAUTILUS_RUN_SPEC_VERSION,
        "output_requests": [
            "backtest_report", "backtest_orders", "backtest_fills",
            "backtest_positions", "backtest_account",
        ],
        "configuration": {
            "shared": {
                "factors": factors,
                "product_selections": {scope: {"paths": paths}},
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
    families.append({
        "strategy_id": "Threshold-1", "kind": "threshold",
        "parameters": {"entry_threshold": threshold, "exit_threshold": threshold - 1},
        "factor_roles": roles,
    })
    families = [family for family in families if family["strategy_id"] in ids]
    job_spec = {"_owner": "alice", "run_spec": run_spec, "execution_binding": binding}
    if window:
        from server.jobs.planning.research_execution import build_execution_plan
        from server.modules.shared.factor_param_utils import unique_frozen_factor_records

        run_spec["configuration"]["shared"]["factors"] = unique_frozen_factor_records(factors)
        requirements = [item["requirement"] for item in binding["inputs"]]
        run_spec["data_requirements"] = requirements
        run_spec["strategy_plan"] = [
            {**family, "strategy_kind": family["kind"]} for family in families
        ]
        backtest = run_spec["configuration"]["analyses"]["backtest"]
        backtest["groups"] = [{"id": identity, "product_scope_ref": scope} for identity in ids]
        contract = backtest["execution"]["nautilus_contract"]
        contract.update(
            contract_version=NAUTILUS_BRIDGE_CONTRACT_VERSION, blockers=[],
            source_adapter={**adapter, "feed_kind": "bar"},
            report_analysis={"selection": "explicit"},
        )
        plan = build_execution_plan("backtest", job_spec)
    else:
        plan = {
            "plan_version": 1, "kind": "nautilus_strategy_family",
            "strategy_families": families,
            "run_window": {"start": settings["start_utc"], "end": settings["end_utc"]},
            "catalog_inputs": catalogs,
            "max_input_bars": sum(int(item["selected_count"]) for item in receipts),
        }
    return job_spec, plan, manifest, receipts, frozen, ids


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--manifest", type=Path, help="isolated pre-staged catalog fixture")
    inputs.add_argument("--t-tl-window", nargs=2, metavar=("START", "END"),
                        help="stage the bound Local Bundle T/TL sources within this UTC window")
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--broker',type=localhost,required=True)
    parser.add_argument('--couch-url',type=localhost,required=True)
    parser.add_argument('--credentials-file',type=Path,required=True)
    parser.add_argument('--expect-warmup-failure',action='store_true',help='verify insufficient history fails before producing reports')
    parser.add_argument('--trading-start',help='formal start; earlier catalog Bars are warmup only')
    parser.add_argument('--diagnostic-only',action='store_true',help='explicitly disable warmup; no formal performance')
    parser.add_argument('--frozen-factors-file',type=Path,help='use actual frozen nested family records instead of the probe')
    parser.add_argument('--complex-match',action='store_true',help='exercise nested SignalAlign/Where and partitioned Rust search')
    parser.add_argument('--family-mode',choices=['mixed','group','threshold'],default='mixed')
    parser.add_argument("--factor-mode", choices=("incremental", "precomputed"), default="precomputed")
    parser.add_argument("--data-io-socket", type=Path, help="isolated host-local Data I/O socket")
    parser.add_argument("--cgroup-memory-mib", type=int, help="verify a Linux v2 cgroup hard limit")
    parser.add_argument("--timeout-seconds", type=int, default=300)
    args = parser.parse_args()
    if args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be positive")
    budget = None
    if args.cgroup_memory_mib is not None:
        from tests.benchmarks.native_worker_cgroup import WorkerCgroupBudget

        if args.cgroup_memory_mib <= 0:
            parser.error("--cgroup-memory-mib must be positive")
        try:
            budget = WorkerCgroupBudget.start(args.cgroup_memory_mib * 1024**2)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
    socket_path = None
    if args.data_io_socket is not None:
        try:
            socket_path = checked_data_io_socket(args.data_io_socket)
        except (OSError, ValueError, RuntimeError) as exc:
            parser.error(str(exc))
    args.root.mkdir(parents=True, exist_ok=False)
    credentials=json.loads(args.credentials_file.read_text())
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
    job_spec, plan, manifest, receipts, frozen, ids = build_strategy_job(args, deployment)
    request('PUT','/'+database)
    env={k:v for k,v in os.environ.items() if not k.startswith(('FACTORTESTER_','TRADERESEARCH_','GTHT_JOB_','TR_'))}
    env.update(FACTORTESTER_BROKER_URL=args.broker,FACTORTESTER_JOB_QUEUE='tr.acceptance',
        FACTORTESTER_DEPLOYMENT_ID=deployment,FACTORTESTER_SERVICE_PORT='8000',
        FACTORTESTER_JOB_DB=str((args.root/'jobs.sqlite').resolve()),
        FACTORTESTER_NAUTILUS_CATALOG_ROOT=str((args.manifest.parent if args.manifest else args.root).resolve()),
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
        owner_issuer='https://identity.invalid/realms/acceptance', owner_subject='alice-acceptance',
        runner_path='server.services.nautilus_bridge.job_executor:execute_nautilus_job',retention_mode='full',
        job_spec=job_spec,job_spec_hash=canonical_hash(job_spec),run_spec_hash=hash_run_spec(run_spec),
        execution_plan=plan,execution_plan_hash=canonical_hash(plan))
    record=repo.create(record);repo.transition(job_id,JobStatus.PLANNING);repo.transition(job_id,JobStatus.QUEUED)
    app=create_app(broker_url=args.broker,queue='tr.acceptance',target_deployment=deployment,target_port=8000)
    started=time.perf_counter();sampled_rss=[]
    pool = "prefork" if budget is not None else "solo"
    verified_children = set()
    with (args.root/'worker.log').open('w') as log:
        worker=subprocess.Popen([sys.executable,'-m','celery','-A','server.jobs.dispatch.worker_app:app','worker',
            f'--pool={pool}','--concurrency=1','--prefetch-multiplier=1',
            '--loglevel=INFO','--without-gossip','--without-mingle','--without-heartbeat'],env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            if budget:
                budget.verify_worker(worker.pid)
            message=DispatchMessage(job_id,1,deployment,record.run_spec_hash,record.job_spec_hash,8000)
            task=app.send_task(TASK_NAME,args=[message.to_dict()])
            deadline = time.monotonic() + args.timeout_seconds
            while time.monotonic()<deadline:
                current=repo.require(job_id)
                execution_pid = current.worker_pid
                if budget is not None and execution_pid and execution_pid not in verified_children:
                    if execution_pid == worker.pid:
                        raise AssertionError("the Job executed in the parent instead of a prefork child")
                    try:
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
            execution_instruments = None
            if args.t_tl_window:
                from tests.benchmarks.native_t_tl_job import verified_execution_instruments

                execution_instruments = verified_execution_instruments(result, job_spec["execution_binding"])
                publications = result["strategy_publications"]
                assert len(publications) == len(ids) and all(count > 0 for count in publications)
            else:
                assert result['strategy_publications']==[manifest['expected_slices']]*len(ids)
                assert result['rank_passes']==(0 if args.family_mode=='threshold' else manifest['expected_slices'])
            assert result['orders']>0
            ref=result.get('report_ref');assert ref,'successful Job must publish its report'
            report=request('GET','/'+database+'/'+urllib.parse.quote(ref,safe=':'))
            (args.root/'couch-report.json').write_text(json.dumps(report,indent=2))
            assert report['job_id']==job_id and report['owner']=='alice'
            from tests.benchmarks.native_report_verification import verify_report_attachments

            report_path = "/" + database + "/" + urllib.parse.quote(ref, safe=":")
            def open_attachment(stored):
                return open_response("GET", report_path + "/" + urllib.parse.quote(stored, safe=""))

            warmup = result.get("warmup") or {}
            first_signal = None
            if args.complex_match and receipts:
                first = min(int(item["first_available_ns"]) for item in receipts)
                first_signal = -(-first // 1800000000000) * 1800000000000
            closed_positions = verify_report_attachments(
                report["attachments"], result, open_attachment,
                expected_live_positions=(
                    len(ids) * len(receipts) if receipts and (args.complex_match or args.frozen_factors_file) else None
                ),
                minimum_fill_ns=(
                    warmup["trading_start_ns"] if warmup.get("performance_eligible") else None
                ),
                strictly_after_ns=first_signal, allowed_fill_instruments=execution_instruments,
                receipt_sha256=repo.load_artifact(
                    job_id=job_id, name="nautilus_receipt.json", owner="alice",
                )["content_hash"],
            )
            if budget:
                cgroup_memory = budget.verify()
            data_window = plan["run_window"]
            if receipts:
                import pandas as pd

                data_window = {
                    "start": pd.Timestamp(min(row["first_available_ns"] for row in receipts), tz="UTC").isoformat(),
                    "end": pd.Timestamp(max(row["last_available_ns"] for row in receipts), tz="UTC").isoformat(),
                }
            receipt={'data_start_utc':data_window['start'],'data_end_utc':data_window['end'],
                'input_kind':manifest.get('input_kind', 'catalog_fixture'),'signal_ref':frozen['ref'],'signal_alias':frozen['alias'],'complex_match':args.complex_match,'family_mode':args.family_mode,'job_id':job_id,'task_id':task.id,'status':current.status.value,'seconds':time.perf_counter()-started,
                'sampled_worker_rss_max_bytes':max(sampled_rss,default=0),'worker_pid':worker.pid,'worker_pool':pool,'terminal_worker_pid':current.worker_pid,'result':result,
                'closed_positions':closed_positions,'cgroup_memory':cgroup_memory,'couchdb_database':database,'verified_attachments':sorted(report['attachments']),
                'limits':'local isolated execution of frozen plan; authoring/planning HTTP and production deployment not covered'}
            (args.root/'receipt.json').write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt))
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


if __name__=='__main__':main()
