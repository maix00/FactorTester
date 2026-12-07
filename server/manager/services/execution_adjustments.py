"""Manager broker for exact, bounded roll-adjustment input reads."""
from __future__ import annotations

import json
from itertools import chain

from server.identity.service_access import ServiceHTTPClient, configured_client
from server.jobs.dispatch.node_service import ExecutionNodeService
from server.jobs.repository.sqlite import JobRepository
from traderesearch_data.execution import offer_from_dict
from tools.data.types import DataColumnRef


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def read_bound_adjustment_inputs(state, *, record, request: dict) -> dict:
    """Forward one request only to the node frozen for this Job's exact column."""
    if not isinstance(request, dict) or set(request) != {
        "column_ref", "contract_uids", "start_date", "end_date", "max_rows",
    }:
        raise ValueError("invalid adjustment input broker request")
    raw_reference = request["column_ref"]
    native_reference = (
        isinstance(raw_reference, dict)
        and raw_reference.get("kind") == "native_column"
    )
    if native_reference:
        if (set(raw_reference) != {"kind", "column", "product_ref"}
                or not isinstance(raw_reference.get("column"), str)
                or not raw_reference["column"]):
            raise ValueError("invalid native adjustment column reference")
        reference = None
        reference_manifest = raw_reference
    else:
        reference = DataColumnRef.from_value(raw_reference)
        reference_manifest = reference.manifest()
    binding = record.job_spec.get("execution_binding") or {}
    bound_rows = binding.get("adjustment_inputs") or ()
    matches = [item for item in bound_rows
               if _canonical(item.get("column_ref")) == _canonical(reference_manifest)]
    if len(matches) != 1:
        raise PermissionError("adjustment column is not part of the frozen Job binding")
    bound = matches[0]
    offer = offer_from_dict(bound["offer"])
    source_authority = offer.installation.authority if reference is None else reference.authority
    source_node_id = offer.installation.node_id if reference is None else reference.node_id
    product_ref = offer.product_ref if reference is None else reference.product_ref
    if (bound.get("source_ref") != offer.source_ref
            or (native_reference and offer.product_ref != reference_manifest["product_ref"])
            or (reference is not None and (
                offer.product_ref != reference.product_ref
                or offer.member_id != reference.member_id
                or offer.installation.authority != reference.authority
                or offer.installation.node_id != reference.node_id
                or offer.installation.bundle_id != reference.bundle_id
                or offer.installation.bundle_version != reference.bundle_version
                or offer.installation.bundle_fingerprint != reference.bundle_fingerprint
                or offer.installation.installation_ref != reference.installation_ref
            ))
            or offer.installation.owner not in {"platform", record.owner}):
        raise PermissionError("frozen adjustment source identity is inconsistent")
    contract_uids = request["contract_uids"]
    if (not isinstance(contract_uids, list) or not contract_uids
            or len(contract_uids) > 2048
            or any(not isinstance(uid, str) or not uid for uid in contract_uids)):
        raise ValueError("invalid adjustment contract list")
    expected_contracts = set(contract_uids)
    if len(expected_contracts) != len(contract_uids):
        raise ValueError("invalid adjustment contract list")
    if type(request["max_rows"]) is not int or not 1 <= request["max_rows"] <= 100_000:
        raise ValueError("invalid adjustment row budget")

    repository = getattr(state, "job_repository", None) or JobRepository()
    service = ExecutionNodeService(repository, manager_id=state.server_id)
    nodes = [row for row in service.directory()
             if row["online"]
             and row["capabilities"]["execution_target"].get("manager_id") == source_authority
             and row["capabilities"]["execution_target"].get("node_id") == source_node_id]
    if len(nodes) != 1:
        raise ValueError("bound adjustment input node is offline or unavailable")
    capabilities = nodes[0]["capabilities"]
    live_offers = [live_offer for item in capabilities.get("offers", ())
                   if (live_offer := offer_from_dict(item)).source_ref == bound["source_ref"]
                   and live_offer.product_ref == product_ref]
    if (len(live_offers) != 1
            or live_offers[0].installation != offer.installation
            or not live_offers[0].available):
        raise ValueError("bound adjustment Bundle installation changed; replan required")
    endpoint = capabilities.get("market_endpoint")
    if not endpoint:
        raise ValueError("bound adjustment input node has no source-history endpoint")
    client = ServiceHTTPClient(
        endpoint, oidc=configured_client("TR_MARKET_OIDC"),
        response_limit=4 * 1024**2, scope="tr:market:read",
    )
    result = client.post_json("/api/execution/market/adjustment-inputs", {
        "principal": record.owner,
        "source_ref": bound["source_ref"],
        "product_ref": product_ref,
        "installation": bound["offer"]["installation"],
        "column_ref": reference_manifest,
        "contract_uids": contract_uids,
        "start_date": request["start_date"],
        "end_date": request["end_date"],
        "max_rows": request["max_rows"],
    })
    if (result.get("source_ref") != bound["source_ref"]
            or result.get("node_id") != source_node_id
            or _canonical(result.get("column_ref")) != _canonical(reference_manifest)):
        raise ValueError("adjustment input node returned a different source identity")
    rows = result.get("rows")
    intervals = result.get("contract_intervals")
    if (not isinstance(rows, list) or len(rows) > request["max_rows"]
            or not isinstance(intervals, list) or len(intervals) > len(contract_uids)):
        raise ValueError("adjustment input node exceeded its response budget")
    if any(
        not isinstance(item, dict)
        or not isinstance(uid := item.get("contract_uid"), str)
        or uid not in expected_contracts
        for item in chain(rows, intervals)
    ):
        raise ValueError("adjustment input node returned an unrequested contract")
    return {
        "column_ref": reference_manifest,
        "source_ref": bound["source_ref"],
        "node_id": source_node_id,
        "contract_intervals": intervals,
        "rows": rows,
    }


def read_job_adjustment_inputs(repository, *, manager_id: str, job_id: str,
                               attempt: int, request: dict) -> dict:
    record = repository.require(str(job_id))
    if record.attempt != attempt:
        raise PermissionError("stale JobAttempt")
    if record.status.value not in {"planning", "running"}:
        raise ValueError("adjustment inputs require an active JobAttempt")
    state = type("ExecutionAdjustmentState", (), {
        "server_id": manager_id, "job_repository": repository,
    })()
    return read_bound_adjustment_inputs(state, record=record, request=request)
