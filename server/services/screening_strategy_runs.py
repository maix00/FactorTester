"""Canonical frozen strategy plan and ordinary Run request preparation."""

from copy import deepcopy
from server.services.screening_strategy_templates import normalize_binding
from server.services.screening_strategy_source import (
    digest,
    freeze_source,
    verify_modules,
)


def freeze_configuration(configuration, owner):
    from server.services.execution_plans import strip_selection
    payload = strip_selection(configuration["payload"])
    analysis = payload.get("analyses", {}).get("screening", {})
    bindings = analysis.get("strategy_bindings")
    if not isinstance(bindings, list) or len(bindings) != 1:
        raise ValueError("one explicit screening strategy instance required per Job")
    plan = normalize_binding(bindings[0])
    params = plan["parameters"]
    source = freeze_source(params["source_snapshot_ref"], params["decision_at"], owner)
    if analysis.get("previous_job_id"):
        from datetime import datetime
        from server.jobs.repository.sqlite import JobRepository
        from server.jobs.states import JobStatus

        previous = JobRepository().require(analysis["previous_job_id"], owner=owner)
        if previous.kind != "screening" or previous.status is not JobStatus.SUCCEEDED:
            raise ValueError(
                "previous state requires a successful screening Job owned by caller"
            )
        from server.jobs.artifacts import load_json_artifact

        artifacts = JobRepository().list_artifacts(job_id=previous.job_id, owner=owner)
        artifact = next((a for a in artifacts if a["name"] == "result"), None)
        if artifact is None:
            raise ValueError("previous screening result artifact unavailable")
        prior = load_json_artifact(artifact["relative_path"], artifact["content_hash"])
        if datetime.fromisoformat(prior["decision_at"]) >= datetime.fromisoformat(
            params["decision_at"]
        ):
            raise ValueError("previous pool decision must precede current decision")
        source["previous_states"] = {
            m["product_ref"]: {k: v for k, v in m.items() if k != "product_ref"}
            for m in prior["members"]
        }
        source["previous_job_ref"] = dict(
            job_id=previous.job_id,
            run_spec_hash=previous.run_spec_hash,
            decision_sha256=prior["decision_sha256"],
        )
    analysis["strategy_bindings"] = [
        {
            k: v
            for k, v in plan.items()
            if k
            in [
                "binding_id",
                "strategy_id",
                "template_ref",
                "revision_ref",
                "parameters",
            ]
        }
    ]
    analysis.setdefault("execution", {"settings": {}})
    run_spec = dict(
        run_spec_version=4,
        owner=owner,
        configuration_id=configuration["configuration_id"],
        configuration_revision=configuration["revision"],
        configuration_fingerprint=configuration["fingerprint"],
        configuration=payload,
        analyses=["screening"],
        strategy_plan=[plan],
        screening_input=source,
        screening_input_sha256=digest(source),
        retention_mode="full",
        output_requests=[],
    )
    return run_spec


def validate_frozen(run_spec):
    if (
        run_spec.get("analyses") != ["screening"]
        or run_spec.get("run_spec_version") != 4
    ):
        raise ValueError("screening-only RunSpec required")
    plans = run_spec.get("strategy_plan")
    if not isinstance(plans, list) or len(plans) != 1:
        raise ValueError("one canonical strategy_plan required")
    raw = {
        k: v
        for k, v in plans[0].items()
        if k
        in ["binding_id", "strategy_id", "template_ref", "revision_ref", "parameters"]
    }
    if normalize_binding(raw) != plans[0]:
        raise ValueError("frozen strategy plan mismatch")
    source = run_spec["screening_input"]
    if digest(source) != run_spec["screening_input_sha256"]:
        raise ValueError("frozen screening input hash mismatch")
    verify_modules(source["source_modules"])
    p = plans[0]["parameters"]
    if source["source_snapshot_ref"] != p["source_snapshot_ref"]:
        raise ValueError("source binding mismatch")
    from datetime import datetime

    if datetime.fromisoformat(
        p["decision_at"]
    ).tzinfo is None or datetime.fromisoformat(
        source["source_observed_at"]
    ) >= datetime.fromisoformat(p["decision_at"]):
        raise ValueError("invalid frozen observation clock")
    saved = run_spec["configuration"]["analyses"]["screening"]["strategy_bindings"]
    if saved != [raw]:
        raise ValueError("configuration and canonical plan disagree")
    return plans[0], source


def prepare(
    configuration,
    owner,
    workspace_id,
    task_name="",
    acting_profile_ref="",
    acting_profile_name="",
):
    spec = freeze_configuration(configuration, owner)
    return dict(
        owner=owner,
        workspace_id=workspace_id,
        task_name=task_name,
        acting_profile_ref=acting_profile_ref,
        acting_profile_name=acting_profile_name,
        configuration=configuration,
        frozen_configuration={**configuration, "payload": spec["configuration"]},
        analyses=["screening"],
        retention_mode="full",
        step_mode=False,
        performance_profile=None,
        margin_execution_profile=None,
        output_requests=[],
        run_spec=spec,
        transient_sources=[],
        transient_strategy_sources=[],
        strategy_specs=[],
        strategy_plan=spec["strategy_plan"],
        strategy_bindings=[],
        custom_strategy_scope={},
        run_input_dependencies=[],
    )


def execution_plan(data):
    plan, source = validate_frozen(data["run_spec"])
    return dict(
        kind="screening",
        products=[r["product_ref"] for r in source["monitor"]["rows"]],
        strategy_plan=deepcopy(data["run_spec"]["strategy_plan"]),
        screening_input_sha256=data["run_spec"]["screening_input_sha256"],
        orders_allowed=False,
        source_snapshot_ref=source["source_snapshot_ref"],
    )


def build_execution_plan(data):
    resolved = execution_plan(data)
    return dict(
        plan_version=1,
        kind="screening",
        resolved=resolved,
        resolved_hash=digest(resolved),
        cache_keys=[
            resolved["screening_input_sha256"] + ":" + digest(resolved["strategy_plan"])
        ],
        notices=[],
        requires_confirmation=False,
    )
