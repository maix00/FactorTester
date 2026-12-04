"""Bound execution-node operation for freezing official settlement inputs."""

from dataclasses import asdict
from importlib import import_module

from server.jobs.dispatch.node_service import target_route
from traderesearch_data.bundles import bundle_content_fingerprint
from traderesearch_data.execution import (
    bind_bar_input, deployment_from_dict, offer_from_dict, requirement_from_dict,
)
from traderesearch_data.nautilus import CatalogHistoryRequirement, CatalogSettlementPin

SETTLEMENT_PLAN_PATH = "/api/execution/market/settlement-plan"
SETTLEMENT_PLAN_BYTES = 4 * 1024**2
_MAX_INSTRUMENTS = 2048
_MAX_TRADING_DAYS = 36_525
_NS_PER_DAY = 86_400_000_000_000


def validate_settlement_plan(value):
    if not isinstance(value, dict) or set(value) != {"rule_set_ref", "settlement_inputs"}:
        raise ValueError("settlement provider returned an invalid plan")
    rule = value["rule_set_ref"]
    pins = value["settlement_inputs"]
    if not isinstance(rule, str) or not rule.strip() or len(rule) > 256:
        raise ValueError("settlement provider omitted the exchange-rule snapshot")
    if not isinstance(pins, dict) or not 1 <= len(pins) <= _MAX_INSTRUMENTS:
        raise ValueError("settlement provider returned invalid instrument coverage")
    for instrument, pin in pins.items():
        if not isinstance(instrument, str) or not instrument.strip() or len(instrument) > 256:
            raise ValueError("invalid settlement instrument identity")
        if pin is not None:
            parsed = CatalogSettlementPin.from_manifest(pin)
            if len(parsed.contract_uid) > 256 or len(parsed.trading_days) > _MAX_TRADING_DAYS:
                raise ValueError("settlement input coverage exceeds its limit")
    return value


def read_settlement_plan(descriptor, *, principal, payload):
    from sources.registry import installed_bundles

    if set(payload) - {"history_requirement"} != {"principal", "route_id", "start_ns", "end_ns", "inputs"}:
        raise ValueError("invalid settlement plan request")
    if target_route(descriptor["target"]) != payload["route_id"]:
        raise ValueError("settlement execution deployment changed")
    target = deployment_from_dict(descriptor["target"])
    inputs = payload["inputs"]
    start_ns, end_ns = payload["start_ns"], payload["end_ns"]
    if (type(start_ns) is not int or type(end_ns) is not int
            or not 0 <= start_ns < end_ns < 2**63
            or end_ns - start_ns > _MAX_TRADING_DAYS * _NS_PER_DAY
            or not isinstance(inputs, list) or not 1 <= len(inputs) <= _MAX_INSTRUMENTS):
        raise ValueError("invalid settlement plan coverage or time window")
    history_args = {}
    if "history_requirement" in payload:
        units = payload["history_requirement"]
        if not isinstance(units, dict) or set(units) != {
            "source_bars", "trading_days", "elapsed_ns", "full_partitions",
        }:
            raise ValueError("invalid settlement history requirement")
        history = CatalogHistoryRequirement(**units)
        if (history.source_bars > 10_000_000
                or history.trading_days + history.full_partitions > _MAX_TRADING_DAYS
                or history.elapsed_ns > _MAX_TRADING_DAYS * _NS_PER_DAY):
            raise ValueError("settlement history exceeds its budget")
        history_args["history_requirement"] = history
    offers = tuple(
        offer_from_dict(row) for row in descriptor["offers"]
        if row["installation"]["owner"] in {"platform", principal}
    )
    by_source = {}
    products = set()
    for row in inputs:
        if not isinstance(row, dict) or set(row) != {"requirement", "source_ref", "installation"}:
            raise ValueError("invalid bound settlement source")
        requirement = requirement_from_dict(row["requirement"])
        if (requirement.product_ref in products or requirement.start_ns > start_ns
                or requirement.end_ns < end_ns):
            raise ValueError("settlement window or products differ from the Bar binding")
        products.add(requirement.product_ref)
        bound = bind_bar_input(
            requirement, target, test_type="backtest", offers=offers,
            selected_source_ref=row["source_ref"],
        )
        if row["installation"] != asdict(bound.offer.installation):
            raise ValueError("settlement source installation changed")
        by_source.setdefault(bound.offer.source_ref, []).append(bound)

    bundles = tuple(installed_bundles())
    pins = {}
    rule_set_ref = None
    for source_inputs in by_source.values():
        offer = source_inputs[0].offer
        installation = offer.installation
        members = [
            member
            for bundle in bundles
            if bundle.bundle_id == installation.bundle_id
            and bundle.version == installation.bundle_version
            and bundle_content_fingerprint(bundle) == installation.bundle_fingerprint
            for member in bundle.members if member.id == offer.member_id
        ]
        if len(members) != 1:
            raise ValueError("installed settlement Bundle member is unavailable")
        integrations = dict(members[0].integrations)
        module, separator, symbol = integrations.get("nautilus_settlement_plan", "").partition(":")
        if not separator or not integrations.get("nautilus_settlement_input"):
            raise ValueError("selected Bundle member has no official settlement provider")
        provider = getattr(import_module(module), symbol)
        value = validate_settlement_plan(provider(
            inputs=tuple(source_inputs), start_ns=start_ns, end_ns=end_ns,
            max_instruments=_MAX_INSTRUMENTS, **history_args,
        ))
        candidate_ref = value["rule_set_ref"]
        if rule_set_ref is not None and rule_set_ref != candidate_ref:
            raise ValueError("settlement sources disagree on the frozen rule snapshot")
        rule_set_ref = candidate_ref
        if pins.keys() & value["settlement_inputs"].keys():
            raise ValueError("several settlement sources claim the same physical instrument")
        pins.update(value["settlement_inputs"])
        if len(pins) > _MAX_INSTRUMENTS:
            raise ValueError("settlement plan exceeds its instrument budget")
    return {"route_id": payload["route_id"], "plan": {
        "rule_set_ref": rule_set_ref, "settlement_inputs": pins,
    }}
