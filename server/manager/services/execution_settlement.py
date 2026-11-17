"""Freeze official settlement inputs on the Manager owning the selected node."""

from dataclasses import replace
from urllib.error import HTTPError, URLError

from server.identity.service_access import ServiceHTTPClient, configured_client
from server.jobs.assurance import canonical_hash
from server.jobs.dispatch.node_settlement import (
    SETTLEMENT_PLAN_BYTES, SETTLEMENT_PLAN_PATH, validate_settlement_plan,
)
from server.services.nautilus_bridge.config import parse_frozen_instrument_execution_policy

_POLICY_PATH = "instrument_execution_policy.daily_settlement"


def _read_bound_plan(service, *, principal, binding, start_ns, end_ns, history_requirement=None):
    route_id = binding["route_id"]
    rows = [row for row in service.directory() if row["deployment_id"] == route_id and row["online"]]
    if len(rows) != 1:
        raise ValueError("settlement execution node is offline")
    capabilities = rows[0]["capabilities"]
    if canonical_hash(capabilities["execution_target"]) != canonical_hash(binding["target"]):
        raise ValueError("settlement execution deployment changed")
    endpoint = capabilities.get("market_endpoint")
    if not endpoint:
        raise ValueError("execution node has no official settlement planning endpoint")
    client = ServiceHTTPClient(
        endpoint, oidc=configured_client("TR_MARKET_OIDC"),
        response_limit=SETTLEMENT_PLAN_BYTES, scope="tr:market:read",
    )
    try:
        response = client.post_json(SETTLEMENT_PLAN_PATH, {
            "principal": principal, "route_id": route_id,
            "start_ns": start_ns, "end_ns": end_ns,
            **({"history_requirement": history_requirement} if history_requirement is not None else {}),
            "inputs": [{
                "requirement": item["requirement"],
                "source_ref": item["source_ref"],
                "installation": item["offer"]["installation"],
            } for item in binding["inputs"]],
        })
    except HTTPError as exc:
        if exc.code in {401, 403}:
            raise PermissionError("settlement source authorization was denied") from exc
        if exc.code in {404, 422}:
            raise ValueError("the selected data sources could not resolve official settlement coverage") from exc
        raise RuntimeError("the execution node's settlement planning service is unavailable") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError("the execution node's settlement planning service is unavailable") from exc
    if response.get("route_id") != route_id:
        raise ValueError("settlement plan came from another execution deployment")
    return validate_settlement_plan(response.get("plan"))


def freeze_bound_settlement(prepared: dict, *, principal: str) -> None:
    """Finalize the target Manager's RunSpec from its authorized node provider."""
    run_spec = prepared["run_spec"]
    configuration = run_spec.get("configuration") or {}
    backtest = (configuration.get("analyses") or {}).get("backtest") or {}
    execution = backtest.get("execution") or {}
    contract = execution.get("nautilus_contract") or {}
    settings = contract.get("settings") or {}
    raw_policy = settings.get("instrument_execution_policy")
    if {"settlement_inputs", "settlement_history_requirement"} & run_spec.keys():
        raise ValueError("official settlement coverage must be resolved by the target Manager")
    if raw_policy is None:
        return
    policy = parse_frozen_instrument_execution_policy(raw_policy)
    if policy.settlement_rule_set_ref is not None:
        raise ValueError("official settlement rules must be resolved by the target Manager")
    if not policy.requires_daily_settlement_adapter:
        return
    if any(item["path"] != _POLICY_PATH for item in contract["blockers"]):
        # Normal planning reports the underlying configuration error first.
        return

    from server.modules.nautilus_workbench.execution_nodes import node_service
    from server.services.nautilus_bridge.catalog_staging import _ns

    from .execution_settlement_history import settlement_history_requirement

    history = settlement_history_requirement(prepared, settings=settings, owner=principal)
    plan = _read_bound_plan(
        node_service(), principal=principal, binding=prepared["execution_binding"],
        start_ns=_ns(settings["start_utc"]), end_ns=_ns(settings["end_utc"]),
        history_requirement=({key: value for key, value in history["combined"].items()
                              if key != "blockers"} if history is not None else None),
    )
    resolved_policy = replace(policy, settlement_rule_set_ref=plan["rule_set_ref"]).manifest()
    settings["instrument_execution_policy"] = resolved_policy
    execution["settings"]["instrument_execution_policy"] = resolved_policy
    contract["blockers"] = [item for item in contract["blockers"] if item["path"] != _POLICY_PATH]
    for item in contract["fields"]:
        if item["path"] == _POLICY_PATH:
            item.update(status="mapped", note="已从绑定数据源丛冻结官方结算价和交易规则快照。")
    run_spec["settlement_inputs"] = plan["settlement_inputs"]
    if history is not None:
        run_spec["settlement_history_requirement"] = history
    prepared["frozen_configuration"]["payload"] = configuration
