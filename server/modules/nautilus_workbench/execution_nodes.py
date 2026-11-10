"""Authorized control-plane projection and explicit node input selection."""
import json
import os
from flask import jsonify, request

from server.jobs.dispatch.node_service import ExecutionNodeService
from server.jobs.repository.sqlite import JobRepository
from server.jobs.assurance import canonical_hash
from server.modules.nautilus_workbench import nautilus_workbench_bp
from server.services.session_runtime import require_user


def node_service():
    manager_id = os.environ.get("FACTORTESTER_SERVER_ID", "").strip()
    if not manager_id:
        raise ValueError("Manager identity must be configured")
    return ExecutionNodeService(JobRepository(), manager_id=manager_id)


def execution_node_resource_ref(manager_id, node_id):
    """Stable per-Manager node identity shared by registration and UMA checks."""
    values = [str(manager_id or "").strip(), str(node_id or "").strip()]
    if any(not value or len(value) > 256 for value in values):
        raise ValueError("execution node Manager and node IDs are required")
    return json.dumps(values, ensure_ascii=False, separators=(",", ":"))


def visible_targets(owner):
    # A Manager-level grant does not authorize use of all its execution nodes.
    from server.identity.keycloak_authorization import (
        AuthorizationUnavailable, keycloak_authorized_objects, keycloak_request_identity,
    )
    from traderesearch_data.execution import offer_from_dict
    identity = keycloak_request_identity()
    if identity is None or identity.username != owner:
        raise AuthorizationUnavailable("verified Keycloak execution identity is required")
    service = node_service()
    rows = service.directory()
    candidates = []
    for row in rows:
        target = row.get("capabilities", {}).get("execution_target") or {}
        if target.get("manager_id") != service.manager_id:
            raise ValueError("execution node belongs to a different Manager")
        node_id = str(target.get("node_id") or "").strip()
        candidates.append((execution_node_resource_ref(service.manager_id, node_id), node_id))
    allowed = keycloak_authorized_objects(identity.token, resource_type="execution_node",
        refs=candidates, scope="use", use_cache=False)
    values = []
    for row in rows:
        capabilities = row["capabilities"]
        if str(capabilities["execution_target"].get("node_id") or "") not in allowed:
            continue
        offers = [offer for offer in capabilities["offers"]
                  if offer["installation"]["owner"] in {"platform", owner}]
        values.append({"route_id": row["deployment_id"], "service_port": row["service_port"],
                       "online": row["online"], "expires_at": row["expires_at"],
                       "target": capabilities["execution_target"], "runtime_adapters": {key:value for key,value in capabilities.get("runtime_adapters",{}).items() if key in {offer_from_dict(item).source_ref for item in offers}}, "market_read_available": bool(capabilities.get("market_endpoint")), "offers": [{**item, "source_ref": offer_from_dict(item).source_ref} for item in offers]})
    return values


def data_column_options(owner, *, product_ref, node_id="", bundle_id="", bundle_owner="",
                        member_id="", query="", offset=0, limit=50):
    """Page exact, authorized node columns without joining by display token.

    Bundle declarations come from the installed manifest snapshot and are
    matched against each offer's full Bundle version/fingerprint/member. The
    path never scans products or activates per-product source predicates.
    """
    from dataclasses import asdict
    from traderesearch_data.bundles import bundle_content_fingerprint
    from traderesearch_data.execution import offer_from_dict
    from tools.data.types import DataColumnRef
    from sources.registry import installed_bundles

    if not isinstance(product_ref, str) or not product_ref.strip() or len(product_ref) > 2048:
        raise ValueError("a bounded product_ref is required")
    for value, name, maximum in ((node_id, "node_id", 256), (bundle_id, "bundle_id", 128),
                                 (bundle_owner, "bundle_owner", 256), (member_id, "member_id", 128),
                                 (query, "query", 128)):
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(f"invalid {name}")
    if type(offset) is not int or not 0 <= offset <= 10_000:
        raise ValueError("offset is outside the supported page range")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")

    declarations = {}
    for bundle in installed_bundles():
        fingerprint = bundle_content_fingerprint(bundle)
        for member in bundle.members:
            declarations[(bundle.bundle_id, bundle.version, fingerprint, member.id)] = (
                bundle, member,
            )

    needle = query.strip().casefold()
    rows = visible_targets(owner)
    total = 0
    options = []
    for row in sorted(rows, key=lambda item: (item["target"]["node_id"], item["route_id"])):
        target_node = str(row["target"].get("node_id") or "")
        if node_id and target_node != node_id:
            continue
        for raw in sorted(row["offers"], key=lambda item: (
            str(item.get("source_ref") or ""), str(item.get("product_ref") or ""),
            str(item.get("member_id") or ""),
        )):
            offer = offer_from_dict(raw)
            installation = offer.installation
            if (not offer.available or offer.product_ref != product_ref
                    or (bundle_id and installation.bundle_id != bundle_id)
                    or (bundle_owner and installation.owner != bundle_owner)
                    or (member_id and offer.member_id != member_id)):
                continue
            declaration = declarations.get((
                installation.bundle_id, installation.bundle_version,
                installation.bundle_fingerprint, offer.member_id,
            ))
            if declaration is None:
                continue
            bundle, member = declaration
            for column in sorted(member.data_columns, key=lambda item: item.key):
                token = column.factor_name_token or column.key
                search_text = " ".join((
                    token, column.key, bundle.bundle_id, bundle.label, member.id,
                    installation.node_id, offer.product_ref,
                    *(label for _, label in bundle.labels),
                    *(label for _, label in member.labels),
                    *(label for _, label in column.labels),
                )).casefold()
                if needle and needle not in search_text:
                    continue
                index = total
                total += 1
                if index < offset or index >= offset + limit:
                    continue
                adjustment = asdict(column.adjustment) if column.adjustment is not None else {}
                ref = DataColumnRef(
                    column_key=column.key, factor_name_token=token,
                    value_type=column.value_type, authority=installation.authority,
                    bundle_id=installation.bundle_id,
                    bundle_version=installation.bundle_version,
                    bundle_fingerprint=installation.bundle_fingerprint,
                    member_id=offer.member_id,
                    installation_ref=installation.installation_ref,
                    node_id=installation.node_id, product_ref=offer.product_ref,
                    series_ref=(offer.product_ref if "/ContinuousSeries/" in offer.product_ref else None),
                    source_column=column.source_column, native_column=column.native_column,
                    adjustment=adjustment,
                )
                options.append({
                    "value": ref.manifest(),
                    "bundle_label": bundle.label,
                    "bundle_labels": dict(bundle.labels),
                    "member_label": member.id,
                    "member_labels": dict(member.labels),
                    "column_label": column.key,
                    "column_labels": dict(column.labels),
                })
    return {"options": options, "total": total, "offset": offset,
            "limit": limit, "has_more": offset + len(options) < total}


def data_column_options_for_query(owner, query):
    def value(name, default=""):
        item = query.get(name, default)
        return item[0] if isinstance(item, (list, tuple)) and item else item

    try:
        offset = int(value("offset", 0))
        limit = int(value("limit", 50))
    except (TypeError, ValueError) as exc:
        raise ValueError("offset and limit must be integers") from exc
    return data_column_options(
        owner, product_ref=value("product_ref"), node_id=value("node_id"),
        bundle_id=value("bundle_id"), bundle_owner=value("bundle_owner"),
        member_id=value("member_id"), query=value("q"), offset=offset, limit=limit,
    )


def bind_adjustment_input_columns(references, rows, *, owner=""):
    """Freeze exact authorized Bundle columns for roll-adjustment inputs.

    These sources are independent of the selected execution node's Bar feeds.
    Every column remains bound by its full DataColumnRef and exact installed
    Bundle declaration; display token, product name, or column key alone is
    never a join key.
    """
    from dataclasses import asdict
    from traderesearch_data.bundles import bundle_content_fingerprint
    from traderesearch_data.execution import offer_from_dict
    from tools.data.types import DataColumnRef
    from sources.registry import installed_bundles

    if not isinstance(references, (tuple, list)) or len(references) > 128:
        raise ValueError("adjustment inputs must be a bounded list of typed columns")
    declarations = {}
    for bundle in installed_bundles():
        fingerprint = bundle_content_fingerprint(bundle)
        for member in bundle.members:
            declarations[(bundle.bundle_id, bundle.version, fingerprint, member.id)] = (
                bundle, member,
            )

    result = []
    seen = set()
    for raw in references:
        reference = DataColumnRef.from_value(raw)
        identity = json.dumps(
            reference.manifest(), sort_keys=True, separators=(",", ":"),
            ensure_ascii=False,
        )
        if identity in seen:
            continue
        seen.add(identity)
        declared_bundle = declarations.get((
            reference.bundle_id, reference.bundle_version,
            reference.bundle_fingerprint, reference.member_id,
        ))
        if declared_bundle is None:
            raise ValueError("adjustment input Bundle/member declaration is unavailable")
        _bundle, member = declared_bundle
        column = next((item for item in member.data_columns
                       if item.key == reference.column_key), None)
        if column is None:
            raise ValueError("adjustment input column key is not declared by its Bundle member")
        for key in ("factor_name_token", "value_type", "source_column", "native_column"):
            expected = getattr(column, key)
            if (reference.manifest().get(key) or None) != (expected or None):
                raise ValueError(f"adjustment input {key} differs from its Bundle declaration")
        declared_adjustment = (
            {} if column.adjustment is None else asdict(column.adjustment)
        )
        if dict(reference.adjustment) != {
            str(key): None if value is None else str(value)
            for key, value in declared_adjustment.items()
        }:
            raise ValueError("adjustment input semantics differ from its Bundle declaration")

        matches = []
        for row in rows:
            target = row.get("target") or {}
            for raw_offer in row.get("offers") or ():
                offer = offer_from_dict(raw_offer)
                installation = offer.installation
                if (
                    offer.product_ref == reference.product_ref
                    and offer.member_id == reference.member_id
                    and installation.authority == reference.authority
                    and installation.node_id == reference.node_id
                    and installation.bundle_id == reference.bundle_id
                    and installation.bundle_version == reference.bundle_version
                    and installation.bundle_fingerprint == reference.bundle_fingerprint
                    and installation.installation_ref == reference.installation_ref
                    and target.get("node_id") == reference.node_id
                    and (not owner or installation.owner in {"platform", owner})
                    and offer.available
                ):
                    matches.append(offer)
        if len(matches) != 1:
            raise PermissionError(
                "adjustment input source is unavailable, ambiguous, or unauthorized"
            )
        offer = matches[0]
        result.append({
            "column_ref": reference.manifest(),
            "source_ref": offer.source_ref,
            "offer": asdict(offer),
        })
    return result


def _prepared_adjustment_input_sources(prepared):
    """Resolve selected frozen roots into typed and native roll input refs."""
    run_spec = prepared.get("run_spec") or {}
    configuration = run_spec.get("configuration") or {}
    shared = configuration.get("shared") or {}
    analyses = configuration.get("analyses") or {}
    backtest = analyses.get("backtest") or {}
    bindings = backtest.get("factor_strategy_bindings") or ()
    if not bindings:
        return (), ()
    roots = []
    for item in bindings:
        if not isinstance(item, dict) or not isinstance(item.get("factor_bindings"), dict):
            raise ValueError("frozen strategy factor bindings are invalid")
        roots.extend(str(ref) for ref in item["factor_bindings"].values())
    from server.modules.shared.run_spec_resolution.factors import RunFactorResolver

    owner = str(prepared.get("owner") or "").strip()
    resolver = RunFactorResolver(
        owner=owner,
        frozen_factors=shared.get("factors") or (),
        external_factor_artifacts=shared.get("external_factor_artifacts"),
    )
    expressions = tuple(
        getattr(resolver.resolve(factor_ref=ref), "expr", None)
        for ref in dict.fromkeys(roots)
    )
    if any(expression is None for expression in expressions):
        raise ValueError("frozen strategy factor has no expression")
    products = tuple(sorted({
        str(path)
        for item in bindings
        for path in (
            (shared.get("product_selections") or {}).get(
                str(item.get("product_group_ref") or ""), {},
            ).get("paths")
            or (shared.get("product_selections") or {}).get(
                str(item.get("product_group_ref") or ""), {},
            ).get("selected_paths")
            or ()
        )
    }))
    from server.services.nautilus_bridge.replay.factor_planning import (
        _required_adjustment_data_columns, _required_adjustment_input_plans,
    )

    from server.services.nautilus_bridge.catalog_plan import catalog_staging_requests
    try:
        signal_products = tuple(
            str(path)
            for request in catalog_staging_requests(run_spec)
            if request.get("role") == "signal"
            for path in request.get("paths", ())
        )
    except ValueError:
        signal_products = products
    if not signal_products:
        signal_products = products
    plans = _required_adjustment_input_plans(
        expressions, products=signal_products or products,
    )
    data_columns = _required_adjustment_data_columns(
        expressions, adjustment_input_plans=plans,
    )
    native_columns = {}
    for definition in plans:
        plan = definition.get("plan") if isinstance(definition, dict) else None
        if not isinstance(plan, dict):
            continue
        columns = plan.get("columns") or ()
        references = plan.get("column_refs") or (None,) * len(columns)
        if len(references) != len(columns):
            raise ValueError("adjustment ratio column identities differ from the frozen plan")
        target_products = (
            (str(definition["product_ref"]),)
            if definition.get("product_ref") else signal_products
        )
        for column, reference in zip(columns, references, strict=True):
            if reference is not None:
                continue
            for product_ref in target_products:
                descriptor = {
                    "kind": "native_column", "column": str(column).upper(),
                    "product_ref": product_ref,
                }
                native_columns[_canonical_json(descriptor)] = descriptor
    field_names = {
        "O": "OPEN", "OPEN": "OPEN", "OA": "OPEN", "OPEN_ADJUSTED": "OPEN",
        "H": "HIGH", "HIGH": "HIGH", "HA": "HIGH", "HIGH_ADJUSTED": "HIGH",
        "L": "LOW", "LOW": "LOW", "LA": "LOW", "LOW_ADJUSTED": "LOW",
        "C": "CLOSE", "CLOSE": "CLOSE", "CA": "CLOSE", "CLOSE_ADJUSTED": "CLOSE",
        "V": "VOLUME", "VOLUME": "VOLUME",
        "VW": "VWAP", "VWAP": "VWAP",
        "TW": "TWAP", "TWAP": "TWAP",
        "SP": "SETTLEMENT_PRICE", "SETTLEMENT_PRICE": "SETTLEMENT_PRICE",
        "PSP": "PRE_SETTLEMENT_PRICE", "PRE_SETTLEMENT_PRICE": "PRE_SETTLEMENT_PRICE",
    }
    seen_nodes = set()
    pending = list(expressions)
    while pending:
        node = pending.pop()
        if id(node) in seen_nodes:
            continue
        seen_nodes.add(id(node))
        if (type(node).__module__ == "tools.factors.host.refs"
                and type(node).__name__ == "ColumnRef"
                and str(getattr(getattr(node, "column", None), "name", "")).endswith("_ADJUSTED")):
            resolved = node.resolve()
            if resolved is not node:
                pending.append(resolved)
        operator = getattr(node, "operator", None)
        manifest_method = getattr(operator, "manifest", None)
        if callable(manifest_method):
            manifest = manifest_method()
            if isinstance(manifest, dict):
                for role, prefix in (
                    ("ratio_numerator", "previous_active_contract_end_"),
                    ("ratio_denominator", "new_contract_previous_trading_day_"),
                ):
                    if manifest.get(f"{role}_source_ref"):
                        continue
                    selector = str(manifest.get(role) or "")
                    if not selector.startswith(prefix):
                        continue
                    suffix = selector[len(prefix):].upper()
                    column = field_names.get(suffix)
                    if column is None:
                        continue
                    for product_ref in signal_products:
                        descriptor = {
                            "kind": "native_column", "column": column,
                            "product_ref": product_ref,
                        }
                        native_columns[_canonical_json(descriptor)] = descriptor
        children = getattr(node, "_operands", ())
        if not children:
            children = getattr(node, "operands", ())
        pending.extend(item for item in children if item is not None)
    return data_columns, tuple(native_columns[key] for key in sorted(native_columns))


def _canonical_json(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )


def _prepared_adjustment_data_columns(prepared):
    return _prepared_adjustment_input_sources(prepared)[0]


def bind_native_adjustment_input_columns(
    references, source_inputs, rows, *, owner="",
):
    """Bind Alpha native fields through the selected source's signal member."""
    from dataclasses import asdict
    from traderesearch_data.bundles import bundle_content_fingerprint
    from traderesearch_data.execution import offer_from_dict
    from sources.registry import installed_bundles

    installed = {}
    for bundle in installed_bundles():
        fingerprint = bundle_content_fingerprint(bundle)
        installed[(bundle.bundle_id, bundle.version, fingerprint)] = bundle

    if not isinstance(references, (tuple, list)) or len(references) > 128:
        raise ValueError("native adjustment inputs exceed the 128-column limit")
    result = []
    seen = set()
    for reference in references:
        if (not isinstance(reference, dict)
                or set(reference) != {"kind", "column", "product_ref"}
                or reference.get("kind") != "native_column"):
            raise ValueError("native adjustment column reference is malformed")
        identity = _canonical_json(reference)
        if identity in seen:
            continue
        seen.add(identity)
        selected = [item for item in source_inputs
                    if item.get("requirement", {}).get("product_ref")
                    == reference["product_ref"]]
        if len(selected) != 1:
            raise ValueError(
                "native adjustment input has no unique selected source for its product"
            )
        selected_offer = offer_from_dict(selected[0]["offer"])
        installation = selected_offer.installation
        bundle = installed.get((
            installation.bundle_id, installation.bundle_version,
            installation.bundle_fingerprint,
        ))
        if bundle is None:
            raise ValueError("native adjustment source Bundle is not installed")
        candidates = []
        for row in rows:
            if row.get("target", {}).get("node_id") != installation.node_id:
                continue
            for raw_offer in row.get("offers") or ():
                offer = offer_from_dict(raw_offer)
                other = offer.installation
                if (offer.product_ref != reference["product_ref"] or not offer.available
                        or other != installation
                        or (owner and other.owner not in {"platform", owner})):
                    continue
                member = next((item for item in bundle.members if item.id == offer.member_id), None)
                integrations = {} if member is None else dict(member.integrations)
                if integrations.get("nautilus_adjustment_reader"):
                    candidates.append((offer, member))
        if len(candidates) != 1:
            raise ValueError(
                "selected Bundle installation has no unique native adjustment reader"
            )
        offer, _member = candidates[0]
        result.append({
            "column_ref": dict(reference),
            "source_ref": offer.source_ref,
            "offer": asdict(offer),
        })
    return result


def bind_prepared_execution(prepared, selection):
    if len(prepared["analyses"]) != 1:
        raise ValueError("an execution target requires exactly one test type")
    requirements = prepared["run_spec"].get("data_requirements") or []
    owner = prepared.get("owner") or require_user()
    rows = visible_targets(owner)
    bundles = selection.get("bundles")
    if bundles is not None:
        keys = {(item["bundle_id"],item["owner"]) for item in bundles}
        if not keys:raise ValueError("select at least one Bundle")
        rows = [{**row,"offers":[offer for offer in row["offers"] if (offer["installation"]["bundle_id"],offer["installation"]["owner"]) in keys]} for row in rows]
    from traderesearch_data.execution import offer_from_dict, requirement_from_dict, deployment_from_dict, compatible_bar_offers
    if selection.get("mode") == "auto":
        if selection.get("manager_id") != node_service().manager_id:
            raise PermissionError("automatic matching is scoped to the selected Manager")
        matches = []
        for row in sorted(rows, key=lambda item: item["route_id"]):
            if not row["online"] or prepared["analyses"][0] not in row["target"]["test_types"]:
                continue
            offers = tuple(offer_from_dict(item) for item in row["offers"])
            sources = {}
            for raw in requirements:
                requirement = requirement_from_dict(raw)
                compatible = compatible_bar_offers(requirement, deployment_from_dict(row["target"]), offers)
                if not compatible:
                    break
                sources[requirement.product_ref] = min(compatible, key=lambda item: item.source_ref).source_ref
            else:
                try:
                    binding = node_service().bind(target=row["target"], requirements=requirements,
                        selections=sources, test_type=prepared["analyses"][0])
                except ValueError:
                    continue
                matches.append(binding)
        if not matches:
            raise ValueError("no authorized online node satisfies all configured Bar requirements")
        selected = matches[0]
        selection = {"target": selected["target"],
                     "sources": {item["requirement"]["product_ref"]: item["source_ref"] for item in selected["inputs"]}}
    target = selection["target"]
    if "sources" not in selection:
        offers = tuple(offer_from_dict(item) for row in rows if canonical_hash(row["target"]) == canonical_hash(target) for item in row["offers"])
        sources = {}
        for raw in requirements:
            requirement = requirement_from_dict(raw)
            compatible = compatible_bar_offers(requirement,deployment_from_dict(target),offers)
            if not compatible:raise ValueError("selected Bundles do not cover the complete configured product group")
            sources[requirement.product_ref] = min(compatible,key=lambda offer:offer.source_ref).source_ref
        selection = {**selection,"sources":sources}
    visible = {offer_from_dict(item).source_ref for row in rows if canonical_hash(row["target"]) == canonical_hash(target)
               for item in row["offers"]}
    if not set(selection["sources"].values()).issubset(visible):
        raise PermissionError("source installation is not visible to this user")
    selections = prepared["run_spec"].get("configuration", {}).get("shared", {}).get("product_selections", {})
    paths = {path for item in selections.values() for path in (item.get("paths") or item.get("selected_paths") or [])}
    if paths != {item["product_ref"] for item in requirements}:
        raise ValueError("Bar requirements must cover exactly the frozen product selection")
    expected = selection.get("expected_installations")
    if expected is not None:
        actual = {item["source_ref"]: item["installation"] for row in rows if canonical_hash(row["target"]) == canonical_hash(target) for item in row["offers"]}
        if set(expected) != set(selection["sources"].values()) or any(actual.get(ref) != install for ref, install in expected.items()):
            raise ValueError("selected installation changed; refresh execution targets")
    bound = node_service().bind(
        target=target, requirements=requirements,
        selections=selection["sources"], test_type=prepared["analyses"][0],
    )
    adjustment_columns, native_columns = _prepared_adjustment_input_sources(prepared)
    adjustment_inputs = bind_adjustment_input_columns(
        adjustment_columns, rows, owner=owner,
    ) if adjustment_columns else []
    if native_columns:
        adjustment_inputs.extend(bind_native_adjustment_input_columns(
            native_columns, bound["inputs"], rows, owner=owner,
        ))
    if len(adjustment_inputs) > 128:
        raise ValueError("frozen adjustment input binding exceeds the 128-column limit")
    if adjustment_inputs:
        bound["adjustment_inputs"] = adjustment_inputs
    return bound


@nautilus_workbench_bp.get("/api/test-authoring/execution-targets")
def execution_targets():
    from server.identity.keycloak_authorization import AuthorizationUnavailable
    try:
        return jsonify({"success": True, "manager_id": node_service().manager_id,
                        "targets": visible_targets(require_user())})
    except AuthorizationUnavailable:
        return jsonify({"success": False, "code": "keycloak_authorization_unavailable",
                        "error": "execution node authorization is unavailable"}), 503


@nautilus_workbench_bp.get("/api/test-authoring/data-column-options")
def execution_data_column_options():
    from server.identity.keycloak_authorization import AuthorizationUnavailable
    try:
        return jsonify({"success": True,
                        **data_column_options_for_query(require_user(), request.args)})
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except PermissionError as exc:
        return jsonify({"success": False, "error": str(exc)}), 403
    except AuthorizationUnavailable:
        return jsonify({"success": False, "code": "keycloak_authorization_unavailable",
                        "error": "execution node authorization is unavailable"}), 503


def peer_execution_route(state, manager_id):
    """Manager control capability, independent of business ports/proxy secrets."""
    from server.manager.domain.federation import ServiceRoute
    peers = [item for item in state.federation_registry.servers(include_offline=False)
             if item.get("server_id") == manager_id]
    if len(peers) != 1:
        raise PermissionError("selected Manager is offline or unauthorized")
    peer = peers[0]
    endpoint = (peer.get("transfer_node") or {}).get("peer_control_endpoint")
    if not endpoint:
        raise ValueError("selected Manager does not advertise a control endpoint")
    return ServiceRoute(server_id=manager_id, role=peer.get("role", ""),
        branch=peer.get("branch", ""), revision=peer.get("revision", ""), port=0,
        peer_control_endpoint=endpoint, remote=True, online=True)


def requirements_for_configuration(configuration, selection, directory):
    """Derive all product/Bar/time inputs from configuration, never picker rows."""
    from dataclasses import asdict
    from datetime import datetime
    from traderesearch_data.execution import BarRequirement
    from server.services.nautilus_bridge.run_spec import _utc_window
    payload=configuration["payload"]
    backtest=payload["analyses"].get("backtest") or {}
    settings=(backtest.get("execution") or {}).get("settings") or {}
    if settings.get("start_utc") and settings.get("end_utc"):
        window={key:settings[key] for key in ("start_utc","end_utc")}
    else:
        window,reason=_utc_window(settings)
        if window is None:raise ValueError(reason)
    def ns(value):
        import pandas as pd
        stamp=pd.Timestamp(value)
        if stamp.tz is None:raise ValueError("configuration time bounds require a timezone")
        return stamp.value
    start,end=ns(window["start_utc"]),ns(window["end_utc"])
    warmup=settings.get("factor_warmup") or {}
    if warmup.get("mode")=="custom":start=ns(warmup["data_start_utc"])
    bundles={(item["bundle_id"],item["owner"]) for item in selection.get("bundles") or []}
    if not bundles:raise ValueError("select at least one Bundle")
    rows=[row for row in directory if row["online"] and (selection.get("mode")=="auto" or canonical_hash(row["target"])==canonical_hash(selection.get("target")))]
    products=sorted({path for group in payload["shared"].get("product_selections",{}).values() for path in (group.get("paths") or group.get("selected_paths") or [])})
    if not products:raise ValueError("strategy must define a frozen product group")
    frequency=str(settings.get("freq_fixed") or "").upper()
    requirements=[]
    for product in products:
        offers=[offer for row in rows for offer in row["offers"] if offer["available"] and offer["product_ref"]==product
                and (offer["installation"]["bundle_id"],offer["installation"]["owner"]) in bundles
                and (not frequency or row.get("runtime_adapters",{}).get(offer["source_ref"],{}).get("frequency")==frequency)]
        contracts={(offer["bar_spec"],offer["price_basis"],offer["time_semantics"]) for offer in offers}
        if len(contracts)!=1:raise ValueError(f"{product}: configure one supported Bar frequency and price/time contract")
        bar,price,timing=next(iter(contracts))
        fields=tuple(sorted(set.intersection(*(set(offer["fields"]) for offer in offers))))
        if not {"open","high","low","close","volume"}.issubset(fields):raise ValueError("selected Bundle has no complete OHLCV contract")
        requirements.append(asdict(BarRequirement(product,bar,price,timing,fields,start,end)))
    return requirements
