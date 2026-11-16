"""Bind the real Local T/TL continuous inputs for an isolated native Job."""

from __future__ import annotations

from dataclasses import asdict

from sources.registry import installed_bundles
from tests.nautilus_source_fixture import resolved_contract_minute_source
from traderesearch_data.bundles import bundle_content_fingerprint
from traderesearch_data.execution import BarOffer, BarRequirement, BundleInstallation

T_TL_SIGNAL_PATHS = tuple(
    f"Product/Futures/ContinuousSeries/_products/{symbol}.CFE::primary_causal_back_adjusted"
    for symbol in ("T", "TL")
)


def source_binding(deployment: str, *, start_ns: int, end_ns: int) -> tuple[dict, dict]:
    adapter = resolved_contract_minute_source().adapter
    bundle, = (
        bundle for bundle in installed_bundles()
        if bundle.bundle_id == "Local"
        and any(member.id == adapter.member_key for member in bundle.members)
    )
    installation = BundleInstallation(
        deployment, deployment, "isolated-local", bundle.bundle_id,
        bundle.version, bundle_content_fingerprint(bundle), "platform",
    )
    runtime = {
        key: getattr(adapter, key)
        for key in ("member_key", "adapter_id", "frequency", "instrument_scope", "clock_policy")
    }
    inputs = []
    for product in T_TL_SIGNAL_PATHS:
        requirement = BarRequirement(
            product, "1-MINUTE-LAST-EXTERNAL", "causal_back_adjusted",
            "interval-end-available-at-close", ("open", "high", "low", "close", "volume"),
            start_ns, end_ns,
        )
        offer = BarOffer(
            installation, adapter.member_key, product, requirement.bar_spec, requirement.price_basis,
            requirement.time_semantics, requirement.fields, start_ns, end_ns, True,
        )
        inputs.append({
            "requirement": asdict(requirement), "offer": asdict(offer),
            "source_ref": offer.source_ref, "runtime_adapter": runtime,
        })
    return {"target": {"manager_id": deployment, "node_id": deployment}, "inputs": inputs}, runtime
