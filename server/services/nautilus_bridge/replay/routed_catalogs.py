"""Project a staged CatalogSet into Nautilus signal and execution inputs."""

from collections import Counter
from pathlib import Path

from traderesearch_data.nautilus import CatalogSet

from ..catalog_identity import catalog_receipt_identity, read_signal_catalog_receipt
from .catalog_replay import ReplayInput, SignalReplayInput


def catalog_set_inputs(catalogs):
    """Build factor inputs, unique execution catalogs and source-bound routes."""

    if not isinstance(catalogs, CatalogSet):
        return None
    if not catalogs.signal_refs or not catalogs.refs or not catalogs.execution_routes:
        raise ValueError("formal RunSpec requires signal, physical and route references")

    inputs = {}
    for ref in catalogs.signal_refs:
        if ref.product_ref in inputs:
            raise ValueError("signal product identity is duplicated in the frozen catalog set")
        inputs[ref.product_ref] = SignalReplayInput(ref.catalog_dir, ref.product_ref, frozen_ref=ref)

    execution_inputs = {}
    path_to_identity = {}
    for ref in catalogs.refs:
        folder = Path(ref.catalog_dir).resolve()
        key = str(folder)
        identity = catalog_receipt_identity(ref)
        if path_to_identity.setdefault(key, identity) != identity:
            raise ValueError("one physical catalog directory aliases multiple frozen source identities")
        execution_inputs.setdefault(key, ReplayInput(folder, ref.contract_uid, frozen_ref=ref))

    receipt_routes: dict[str, Counter[tuple[str, int, int, str, str]]] = {}
    for ref in catalogs.signal_refs:
        receipt = read_signal_catalog_receipt(ref)
        receipt_routes[ref.product_ref] = Counter(
            (str(row["contract_uid"]), int(row["effective_at_ns"]),
             int(row["observed_at_ns"]), str(row["mapping_ref"]),
             str(row.get("availability_basis", "first_bar_observation")))
            for row in receipt.get("route_observations", ())
        )

    route_rows = []
    for route in catalogs.execution_routes:
        signal = route.signal_ref
        execution = route.execution_ref
        folder = str(Path(execution.catalog_dir).resolve())
        if folder not in execution_inputs:
            raise ValueError("typed execution route has no physical catalog input")
        route_rows.append({
            "product_ref": signal.product_ref,
            "execution_catalog_key": folder,
            "effective_at_ns": route.effective_at_ns,
            "observed_at_ns": route.observed_at_ns,
            "mapping_ref": route.mapping_ref,
            "availability_basis": route.availability_basis,
            "identity": {
                "signal_authority": signal.authority,
                "signal_bundle_id": signal.bundle_id,
                "signal_member_id": signal.member_id,
                "signal_series_ref": signal.series_ref,
                "signal_source_revision": str(signal.source_revision or ""),
                "execution_authority": execution.authority,
                "execution_bundle_id": execution.bundle_id,
                "execution_member_id": execution.member_id,
                "execution_bundle_version": execution.bundle_version,
                "execution_bundle_fingerprint": execution.bundle_fingerprint,
                "execution_manager_id": execution.source_manager_id,
                "execution_node_id": execution.source_node_id,
                "execution_installation_ref": execution.source_installation_ref,
                "execution_source_product_ref": execution.source_product_ref,
                "execution_contract_uid": execution.contract_uid,
                "execution_source_revision": str(execution.source_revision or ""),
            },
        })
    if not route_rows:
        raise ValueError("typed catalog set has no point-in-time execution routes")

    by_product: dict[str, Counter[tuple[str, int, int, str, str]]] = {}
    for route in catalogs.execution_routes:
        by_product.setdefault(route.product_ref, Counter())[(
            route.contract_uid, route.effective_at_ns, route.observed_at_ns,
            route.mapping_ref, route.availability_basis,
        )] += 1
    if set(by_product) != set(receipt_routes):
        raise ValueError("signal receipt and typed execution route product sets differ")
    for product_ref, routes in by_product.items():
        if routes != receipt_routes[product_ref]:
            raise ValueError(
                f"signal receipt route observations differ from typed routes: {product_ref}"
            )
    return inputs, execution_inputs, tuple(route_rows), catalogs


def term_curve_inputs(catalogs: CatalogSet) -> tuple[dict, ...]:
    curve_catalogs = {}
    for signal_ref in catalogs.signal_refs:
        term_ref = signal_ref.term_curve_catalog
        if term_ref is None:
            continue
        catalog_key = term_ref.catalog_dir.resolve(strict=True)
        replay_input = term_ref.replay_input()
        previous = curve_catalogs.setdefault(catalog_key, replay_input)
        if previous != replay_input:
            raise ValueError("term-curve catalog has conflicting source references")
    term_curve_catalogs = tuple(curve_catalogs.values())
    return term_curve_catalogs


def signal_catalog_aliases(catalogs: CatalogSet) -> tuple[dict[str, str], set[str]]:
    alias_targets: dict[str, set[str]] = {}

    def add_alias(alias: str, product_ref: str) -> None:
        alias_targets.setdefault(alias, set()).add(product_ref)

    for ref in catalogs.signal_refs:
        add_alias(ref.product_ref, ref.product_ref)
        add_alias(ref.series_ref, ref.product_ref)
        add_alias(ref.source_product_ref, ref.product_ref)
    for route in catalogs.execution_routes:
        add_alias(route.contract_uid, route.product_ref)
    aliases = {
        alias: next(iter(products))
        for alias, products in alias_targets.items() if len(products) == 1
    }
    ambiguous_aliases = {
        alias for alias, products in alias_targets.items() if len(products) > 1
    }
    return aliases, ambiguous_aliases
