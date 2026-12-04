"""Execute the pinned source-owned callbacks; no new pool or trading engine."""

import json, subprocess, sys, tempfile
from pathlib import Path
from server.services.screening_strategy_runs import validate_frozen
from server.services.screening_strategy_source import digest

_CHILD = r"""
import json,sys
sys.addaudithook(lambda event,args: (_ for _ in ()).throw(RuntimeError('screening worker forbids network')) if event=='socket.connect' else None)
sys.path.insert(0,sys.argv[1])
from src.fund_selection.screening import pool_runtime as provider
v=json.load(sys.stdin);p=v['parameters'];original=provider.policy
provider.policy=lambda watch,negative:original(watch,negative,p['rank__revision'].removesuffix('.v1'))
watch=p['observe__revision']=='operational-events.v1';negative='no-empirical-rejection' in p['enter__revision']
arm=('negative_then_rank' if negative else 'direct')+('_watch' if watch else '')
scenario={'capacity_formula':p['capacity__formula'],'fraction':p['capacity__fraction']}
config={'study_id':'ordinary-screening-only','scenarios':{'configured':scenario},'arms':[arm],'primary_scenario':'configured'}
s=v['source'];previous={'scenarios':{'configured':{'arms':{arm:{'states':s['previous_states']}}}}}
r=provider.materialize(s['monitor'],config,p['decision_at'],s['events'],previous)
result=r['scenarios']['configured']['arms'][arm]
if result['components']!=v['components']:raise ValueError('source component implementation differs from frozen binding')
print(json.dumps(result,ensure_ascii=False,allow_nan=False))
"""


_RUNNERS_BY_REVISION = {"research-screening:source-pools:revision:1": _CHILD}


def execute(run_spec):
    plan, source = validate_frozen(run_spec)
    # Source implementations are allowlisted by exact content in validate_frozen;
    # users cannot provide arbitrary scripts or runtime import paths.
    with tempfile.TemporaryDirectory(prefix="tr-screening-") as directory:
        for name, code in source["source_modules"].items():
            target = Path(directory) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(code)
        child = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                _RUNNERS_BY_REVISION[plan["revision_ref"]],
                directory,
            ],
            input=json.dumps(
                dict(
                    source=source,
                    parameters=plan["parameters"],
                    components=plan["components"],
                ),
                ensure_ascii=False,
                allow_nan=False,
            ),
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        if child.returncode:
            raise ValueError(
                "pinned screening provider failed: " + child.stderr[-1500:]
            )
        result = json.loads(child.stdout)
    if (
        result.get("orders_emitted") is not False
        or result.get("execution_status") != "not_executed"
    ):
        raise ValueError("screening-only execution contract violated")
    metadata = {
        r["product_ref"]: {
            k: r[k]
            for k in [
                "code",
                "name",
                "category_name",
                "benchmark",
                "benchmark_role",
                "as_of",
                "window_start",
                "relative_performance",
                "relative_performance_unit",
                "data_gaps",
                "risk_flags",
                "evidence_grade",
                "portfolio_ref",
                "portfolio_proxy_ref",
                "identity_scope",
                "parent_deduplication_certified",
            ]
            if k in r
        }
        for r in source["monitor"]["rows"]
    }
    return dict(
        success=True,
        kind="screening",
        strategy_id=plan["strategy_id"],
        strategy_revision=plan["revision_ref"],
        components=plan["components"],
        parameters=plan["parameters"],
        source_snapshot_ref=source["source_snapshot_ref"],
        source_candidate_version=source["monitor"]["candidate_version"],
        source_input_sha256=run_spec["screening_input_sha256"],
        provider_bundle=source["provider_bundle"],
        source_observed_at=source["source_observed_at"],
        decision_at=plan["parameters"]["decision_at"],
        research_grain="share",
        taxonomy_binding=result["taxonomy_binding"],
        state_counts=result["state_counts"],
        members=[
            dict(product_ref=p, **metadata[p], **s)
            for p, s in sorted(result["states"].items())
        ],
        unresolved_prior_members=[
            dict(
                product_ref=p,
                reason="missing_from_current_snapshot; eligibility_unknown_not_disqualification",
            )
            for p in sorted(
                set(source["previous_states"])
                - {r["product_ref"] for r in source["monitor"]["rows"]}
            )
        ],
        groups=[dict(group_ref=g, **v) for g, v in sorted(result["groups"].items())],
        target_products=result["target_products"],
        event_audit=result["event_audit"],
        orders_emitted=False,
        orders=[],
        actual_holdings_supplied=False,
        qualification_certified=False,
        predictive_acceptance=False,
        execution_status="not_executed",
        decision_sha256=digest(result),
    )


def run_screening(payload, sink, cancel_event):
    if cancel_event.is_set():
        sink.emit_error("screening cancelled", cancelled=True)
        return
    sink.emit_start(total=1, phase="screening")
    # A persisted planning hash is rechecked by the generic worker; independently
    # validate the complete frozen source/plan before any source code executes.
    result = execute(payload["run_spec"])
    if cancel_event.is_set():
        sink.emit_error("screening cancelled", cancelled=True)
        return
    sink.emit_result(result)


class ScreeningJobExecutor:
    """Thin existing process/JSON-artifact adapter; large results stay out of listings."""

    def execute(self, record, message, context):
        from server.jobs.dispatch.executors import ProcessRunnerExecutor
        from server.jobs.dispatch.worker import ExecutionOutcome
        from server.jobs.artifacts import artifact_root
        from server.jobs.json_artifact_writer import write_json_artifact

        outcome = ProcessRunnerExecutor({"screening": run_screening}).execute(
            record, message, context
        )
        if not outcome.succeeded or outcome.cancelled:
            return outcome
        full = outcome.result_summary
        relative = (
            "screening/"
            + digest(record.job_id)
            + "/attempt-"
            + str(record.attempt)
            + "/result.json"
        )
        receipt = write_json_artifact(artifact_root() / relative, full)
        context.repository.record_artifact(
            job_id=record.job_id,
            name="result",
            relative_path=relative,
            content_type="application/json",
            content_hash=receipt.content_hash,
            size_bytes=receipt.size_bytes,
            retention_mode="retained",
            artifact_role="output",
            artifact_kind="core",
            file_name="screening-result.json",
            title_zh="研究池成员与决策证据",
        )
        keys = [
            "success",
            "kind",
            "strategy_id",
            "strategy_revision",
            "source_snapshot_ref",
            "source_candidate_version",
            "source_input_sha256",
            "source_observed_at",
            "decision_at",
            "research_grain",
            "state_counts",
            "orders_emitted",
            "qualification_certified",
            "predictive_acceptance",
            "execution_status",
            "decision_sha256",
        ]
        summary = {k: full[k] for k in keys}
        summary.update(
            member_count=len(full["members"]),
            orders=[],
            result_artifact="result",
            result_sha256=receipt.content_hash,
        )
        return ExecutionOutcome(summary)
