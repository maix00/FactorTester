"""Bind the real Local T/TL continuous inputs for an isolated native Job."""

from __future__ import annotations

import os
from dataclasses import asdict

from traderesearch_data.bundles import bundle_content_fingerprint
from traderesearch_data.execution import BarOffer, BarRequirement, BundleInstallation

T_TL_SIGNAL_PATHS = tuple(
    f"Product/Futures/ContinuousSeries/_products/{symbol}.CFE::primary_causal_back_adjusted"
    for symbol in ("T", "TL")
)


def isolated_worker_environment() -> dict[str, str]:
    from server.services.nautilus_bridge.catalog_plan import configured_catalog_bar_budget

    environment = {
        name: value for name, value in os.environ.items()
        if not name.startswith(("FACTORTESTER_", "TRADERESEARCH_", "GTHT_JOB_", "TR_"))
    }
    # The live worker ceiling also applies to an already frozen plan.
    environment["TR_MAX_INPUT_BARS"] = str(configured_catalog_bar_budget())
    return environment


def source_binding(deployment: str, *, start_ns: int, end_ns: int) -> tuple[dict, dict]:
    from sources.registry import installed_bundles
    from tests.nautilus_source_fixture import resolved_contract_minute_source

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


def verified_execution_instruments(result: dict, binding: dict) -> set[str]:
    """Identify the explicitly routed physical contracts from the frozen source offer."""
    expected = {
        item["requirement"]["product_ref"]: BundleInstallation(**item["offer"]["installation"])
        for item in binding["inputs"]
    }
    routes = result["execution_route_provenance"]
    assert len(routes) == result["execution_route_count"], "route count differs from provenance"
    assert {row["signal_series_ref"] for row in routes} == set(expected), "missing T/TL signal route"
    assert {row["product_ref"] for row in routes} == set(result["products"]), "unknown result product"
    instruments = set()
    for route in routes:
        installation = expected[route["signal_series_ref"]]
        assert (
            route["execution_installation_ref"] == installation.installation_ref
            and route["execution_bundle_fingerprint"] == installation.bundle_fingerprint
            and route["execution_manager_id"] == installation.authority
            and route["execution_node_id"] == installation.node_id
        ), "execution route differs from the frozen Bundle installation"
        venue, kind, root, month = route["execution_contract_uid"].split("|")
        symbol = route["signal_series_ref"].rsplit("/", 1)[-1].split(".", 1)[0]
        instrument = route["execution_instrument_id"]
        assert (venue, kind, root) == ("CFFEX", "F", symbol), "route must use a listed T/TL contract"
        assert instrument == f"{root}{month}.{venue}", "execution instrument differs from contract identity"
        instruments.add(instrument)
    return instruments
