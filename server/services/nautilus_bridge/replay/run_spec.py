"""Resolve frozen RunSpec inputs into the native replay boundary."""
from __future__ import annotations

from contextlib import ExitStack
from datetime import date, datetime, timezone
import hashlib
import json
import os
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from server.jobs.report_outputs.definitions import validate_test_output_requests
from server.jobs.report_outputs.native_backtest import (
    FACTOR_SERIES, FACTOR_SERIES_FILE, NATIVE_REPORT_FILES,
)
from server.services.nautilus_bridge.replay.catalog_replay import (
    ReplayInput, SignalReplayInput, catalog_receipt_identity, verify_catalog_receipt_identity,
)
from server.services.nautilus_bridge.replay import family_policy, factor_planning
from server.services.nautilus_bridge.replay.strategy import (
    run_strategy_families_replay,
)
from .factor_artifacts import (
    MAX_FACTOR_ARTIFACT_BYTES, factor_artifact_directory, write_factor_manifest,
)
from tools.data.types.time_freq import DataFreq
from traderesearch_data.nautilus import CatalogSet


def _catalog_set_inputs(catalogs):
    """Build factor inputs, unique execution catalogs and source-bound routes."""

    if not isinstance(catalogs, CatalogSet):
        return None
    if not catalogs.signal_refs or not catalogs.refs or not catalogs.execution_routes:
        raise ValueError("formal RunSpec requires signal, physical and route references")

    inputs = {}
    for ref in catalogs.signal_refs:
        if ref.product_ref in inputs:
            raise ValueError("signal product identity is duplicated in the frozen catalog set")
        term = ref.term_curve_catalog
        if term is not None:
            root = Path(term.catalog_dir).resolve(strict=True)
            for relative, type_name, expected_bytes, expected_hash in term.catalog_files:
                path = (root / relative).resolve(strict=True)
                if not path.is_relative_to(root) or not path.is_file():
                    raise ValueError("term-curve catalog file escapes its frozen root")
                stat = path.stat()
                if stat.st_size != expected_bytes:
                    raise ValueError("term-curve catalog file size differs from its frozen receipt")
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() != expected_hash:
                    raise ValueError("term-curve catalog file hash differs from its frozen receipt")
                if type_name != term.type_name:
                    raise ValueError("term-curve catalog file type differs from its frozen identity")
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


    receipt_routes: dict[str, Counter[tuple[str, int, int, str]]] = {}
    for ref in catalogs.signal_refs:
        folder = Path(ref.catalog_dir).resolve(strict=True)
        receipt = json.loads(
            (folder / "factor_tester_signal_catalog_receipt.json").read_text()
        )
        verify_catalog_receipt_identity(receipt, ref)
        if receipt.get("schema_version", 1) >= 2:
            if receipt.get("adjustment_policy") != ref.adjustment_policy.manifest():
                raise ValueError(
                    "signal adjustment policy differs from its typed catalog reference"
                )
        receipt_routes[ref.product_ref] = Counter(
            (str(row["contract_uid"]), int(row["effective_at_ns"]),
             int(row["observed_at_ns"]), str(row["mapping_ref"]))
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

    by_product: dict[str, Counter[tuple[str, int, int, str]]] = {}
    for route in catalogs.execution_routes:
        by_product.setdefault(route.product_ref, Counter())[(
            route.contract_uid, route.effective_at_ns, route.observed_at_ns,
            route.mapping_ref,
        )] += 1
    if set(by_product) != set(receipt_routes):
        raise ValueError("signal receipt and typed execution route product sets differ")
    for product_ref, routes in by_product.items():
        if routes != receipt_routes[product_ref]:
            raise ValueError(
                f"signal receipt route observations differ from typed routes: {product_ref}"
            )
    return inputs, execution_inputs, tuple(route_rows), catalogs


def _run_window_date(value: object) -> date:
    from zoneinfo import ZoneInfo

    text = str(value or "").strip()
    if not text:
        raise ValueError("roll adjustment input requires a frozen RunSpec window")
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(ZoneInfo("Asia/Shanghai")).date()


def run_strategy_family_run_spec(
    *, job_spec: dict[str, Any], plan: dict[str, Any], output_dir: Path,
    adjustment_reader=None,
) -> dict[str, Any]:
    """Resolve frozen factor roles and product catalogs from one Job RunSpec."""
    with ExitStack() as staging_scope:
        return _run_strategy_family_run_spec(
            job_spec=job_spec, plan=plan, output_dir=Path(output_dir),
            adjustment_reader=adjustment_reader, staging_scope=staging_scope,
        )


def _run_strategy_family_run_spec(
    *, job_spec: dict[str, Any], plan: dict[str, Any], output_dir: Path,
    adjustment_reader, staging_scope: ExitStack,
) -> dict[str, Any]:
    from server.modules.shared.run_spec_resolution.factors import RunFactorResolver
    from server.services.nautilus_bridge.runtime_status import nautilus_runtime_status
    from server.services.nautilus_bridge.strategy_families import (
        CrossSectionalGroup, ThresholdState,
    )

    runtime = nautilus_runtime_status()
    if not runtime["compatible"]:
        raise ValueError(
            "Nautilus runtime unavailable or version-mismatched: "
            f"found={runtime['version'] or 'missing'} expected={runtime['expected']}"
        )

    # A formal Job must never inherit the convenience replay helper's
    # synthetic account, zero fees or implicit venue when its frozen contract
    # is absent. Reject before resolving strategy code or staging market data.
    run_spec_value = job_spec.get('run_spec') if isinstance(job_spec, dict) else None
    configuration = run_spec_value.get('configuration') if isinstance(run_spec_value, dict) else None
    analyses = configuration.get('analyses') if isinstance(configuration, dict) else None
    backtest = analyses.get('backtest') if isinstance(analyses, dict) else None
    execution = backtest.get('execution') if isinstance(backtest, dict) else None
    contract = execution.get('nautilus_contract') if isinstance(execution, dict) else None
    settings = contract.get('settings') if isinstance(contract, dict) else None
    if not isinstance(settings, dict):
        raise ValueError('strategy Job requires frozen Nautilus execution settings')
    report_analysis = contract.get("report_analysis") or {}
    requested_outputs = run_spec_value.get("output_requests")
    if report_analysis.get("selection") == "explicit":
        requested_outputs = validate_test_output_requests(requested_outputs, ("backtest",))
    selected_outputs = frozenset(requested_outputs or ())
    report_outputs = selected_outputs.intersection(NATIVE_REPORT_FILES)
    from server.services.nautilus_bridge.config import (
        NATIVE_BAR_REPLAY_CAPABILITIES,
        compile_frozen_execution_plan,
    )
    settlement_pins = plan.get("settlement_inputs")
    if settlement_pins is not None and not isinstance(settlement_pins, dict):
        raise ValueError("frozen settlement inputs must map physical instrument identities")
    capabilities = NATIVE_BAR_REPLAY_CAPABILITIES
    if settlement_pins is not None:
        capabilities = capabilities | {"daily_settlement"}
    execution_plan = compile_frozen_execution_plan(
        settings, feed_kind='bar',
        adapter_capabilities=capabilities,
    )

    templates=plan.get('strategy_families')
    if templates is None:templates=[plan.get('strategy')]
    if not isinstance(templates,list) or not templates or any(not isinstance(x,dict) for x in templates):
        raise ValueError('strategy plan is missing')
    shared=((job_spec.get('run_spec') or {}).get('configuration') or {}).get('shared') or {}
    resolver=RunFactorResolver(owner=str(job_spec.get('_owner') or job_spec.get('owner') or ''),
        frozen_factors=shared.get('factors') or [],external_factor_artifacts=shared.get('external_factor_artifacts'))
    resolved_factors={};consumers=[]
    for i,template in enumerate(templates):
        kind=str(template.get('kind') or '');parameters=template.get('parameters') or {}
        if kind=='cross_sectional_group':
            allocation_policy = str(parameters.get('allocation_policy') or 'equal_notional')
            family=CrossSectionalGroup(
                family_policy._family_integer(parameters.get('split_count'), 'split_count', default=0),
                family_policy._family_integer(parameters.get('group_index'), 'group_index', default=0),
                str(parameters.get('screen_rule') or 'disabled'),
                float(parameters.get('screen_lower') or 0),
                float(parameters.get('screen_upper') or 0),
                str(parameters.get('position_policy') or 'rebalance_to_target'),
                str(parameters.get('rebalance_trigger') or 'on_factor_signal'),
                allocation_policy,
                str(parameters.get('sizing_transform') or 'proportional'),
                family_policy._family_integer(
                    parameters.get('volatility_lookback'),
                    'volatility_lookback',
                    default=20,
                ),
                str(parameters.get('volatility_warmup') or 'equal_notional'),
                str(parameters.get('quantity_rounding_policy') or 'floor_to_lot'),
            )
        elif kind=='threshold':
            family=ThresholdState(
                float(parameters.get('entry_threshold') or 0),
                float(parameters.get('exit_threshold') or 0),
                str(parameters.get('side_mode') or 'long_short'),
                str(parameters.get('quantity_rounding_policy') or 'floor_to_lot'),
                str(parameters.get('threshold_mode') or 'absolute'),
                float(parameters.get('quantile_entry', 0.8)),
                float(parameters.get('quantile_exit', 0.6)),
            )
        else:raise ValueError(f'unsupported strategy family: {kind}')
        roles=template.get('factor_roles')
        if not isinstance(roles,dict) or not roles:raise ValueError('strategy has no factor role bindings')
        if kind == "cross_sectional_group":
            allowed_roles = {"signal", "ranking", "screen", "sizing"}
        elif kind == "threshold":
            allowed_roles = {"signal", "entry", "exit"}
        else:
            allowed_roles = {"signal"}
        unknown_roles = set(map(str, roles)) - allowed_roles
        if unknown_roles:
            raise ValueError(
                "strategy family has unconsumed factor roles: "
                + ", ".join(sorted(unknown_roles))
            )
        bindings={};factor_refs={}
        for role,binding in roles.items():
            if not isinstance(binding,dict):raise ValueError(f'factor role {role!r} has an invalid binding')
            ref=str(binding.get('ref') or '')
            if not ref.startswith('factor:v2:'):raise ValueError(f'factor role {role!r} must freeze its immutable ref')
            if ref not in resolved_factors:
                factor=resolver.resolve(factor_ref=ref,alias=str(binding.get('alias') or ''))
                expression=getattr(factor,'expr',None)
                if expression is None:raise ValueError(f'factor role {role!r} has no FactorExpr')
                resolved_factors[ref]=expression
            bindings[str(role)]=resolved_factors[ref];factor_refs[str(role)]=ref
        if "signal" not in bindings and len(bindings) == 1:
            role = next(iter(bindings))
            if not (kind == "threshold" and role in {"entry", "exit"}):
                bindings = {"signal": bindings[role]}
                factor_refs = {"signal": factor_refs[role]}
        if kind == "threshold" and "signal" not in bindings:
            raise ValueError("threshold strategies require a signal factor role")
        consumers.append(dict(strategy_id=str(template.get('strategy_id') or f'FactorFamily-{i:03}'),
            family=family,factor_bindings=bindings,factor_refs=factor_refs,products=template.get('products') or None))
    term_columns = factor_planning._required_term_curve_columns(
        expression
        for consumer in consumers
        for expression in consumer["factor_bindings"].values()
    )
    catalogs = plan.get("catalog_inputs")
    source_adapter = plan.get("source_adapter") or {}
    window = plan.get("run_window") or {}
    staging_requests = plan.get("catalog_staging")
    needs_staging = not (isinstance(catalogs, CatalogSet) or isinstance(catalogs, dict) and catalogs)
    if needs_staging:
        from server.services.nautilus_bridge.catalog_plan import catalog_staging_requests

        if not isinstance(run_spec_value, dict):
            raise ValueError("strategy plan has no product catalogs and no RunSpec")
        staging_requests = staging_requests or catalog_staging_requests(run_spec_value)
    signal_products = tuple(dict.fromkeys(
        str(path)
        for request in (staging_requests or ())
        if isinstance(request, dict) and request.get("role") == "signal"
        for path in request.get("paths", ())
    ))
    if not signal_products and isinstance(catalogs, CatalogSet):
        signal_products = tuple(ref.product_ref for ref in catalogs.signal_refs)
    factor_expressions = family_policy._family_factor_expressions(consumers)
    adjustment_input_plans = factor_planning._required_adjustment_input_plans(
        factor_expressions, products=signal_products,
        factor_mode=execution_plan.factor_mode,
    )
    adjustment_data_columns = factor_planning._required_adjustment_data_columns(
        factor_expressions, adjustment_input_plans=adjustment_input_plans,
    )
    adjustment_operators = factor_planning._required_adjustment_operators(factor_expressions)
    if needs_staging:
        from server.services.nautilus_bridge.catalog_staging import stage_run_spec_catalogs
        from server.services.nautilus_bridge.warmup import (
            derive_catalog_history_requirement, freeze_warmup_settings,
        )

        data_start = str(window.get("start") or "")
        performance_start = str(
            execution_plan.start_utc if execution_plan is not None
            else data_start
        )
        history_requirement = None
        warmup_policy = (
            execution_plan.factor_warmup if execution_plan is not None
            and execution_plan.factor_warmup is not None
            else freeze_warmup_settings()
        )
        if execution_plan is not None and warmup_policy.mode == "auto":
            frequency = str(source_adapter.get("frequency") or "")
            if not frequency:
                raise ValueError("automatic factor warmup requires a frozen source frequency")
            history_requirement = derive_catalog_history_requirement(
                factor_expressions,
                source_freq=DataFreq(frequency),
                products=signal_products,
                factor_mode=execution_plan.factor_mode,
            )
        if execution_plan is not None and warmup_policy.mode == "custom":
            from server.services.nautilus_bridge.catalog_staging import _ns

            custom_start = execution_plan.factor_warmup.data_start_utc
            if _ns(custom_start) > _ns(execution_plan.start_utc):
                raise ValueError("custom warmup starts after the run window")
            # The portable plan can already require an earlier frozen tape.
            # Keep it intact: trimming can change periodic scope anchors even
            # when the remaining bars satisfy a window's nominal history.
            if _ns(custom_start) < _ns(data_start):
                data_start = custom_start
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        catalog_root = Path(staging_scope.enter_context(TemporaryDirectory(
            prefix=".nautilus-catalogs-", dir=output_dir.parent,
        )))
        catalogs = stage_run_spec_catalogs(
            staging_requests=staging_requests,
            source_key=str(source_adapter.get("member_key") or ""),
            frequency=str(source_adapter.get("frequency") or ""),
            start_utc=data_start,
            end_utc=str(window.get("end") or ""),
            target_root=catalog_root,
            max_input_bars=plan.get('max_input_bars'),
            execution_binding=plan.get("execution_binding"),
            job_owner=str(job_spec.get("_owner") or job_spec.get("owner") or ""),
            term_columns=term_columns,
            performance_start_utc=performance_start,
            history_requirement=history_requirement,
        )
        plan = {**plan, "catalog_inputs": catalogs}
    requires_dual_plane = (
        isinstance(staging_requests, (list, tuple))
        and any(isinstance(item, dict) and item.get("role") == "signal"
                for item in staging_requests)
    )
    if requires_dual_plane and not isinstance(catalogs, CatalogSet):
        raise ValueError(
            "formal RunSpec staging requires typed signal catalogs and physical execution routes"
        )
    if plan.get("session_calendar") is None:
        try:
            from server.services.nautilus_bridge.catalog_staging import (
                build_run_spec_session_calendar,
            )
            plan["session_calendar"] = build_run_spec_session_calendar(
                catalogs=catalogs,
                timezone=(
                    (contract.get("source_adapter") or {}).get("timezone")
                    or settings.get("timezone")
                ),
            )
        except (OSError, ValueError) as error:
            # A fixed-window factor can still run.  A session-window factor
            # must fail its own compilation instead of silently using 1 bar.
            plan["session_calendar_error"] = str(error)
    typed_inputs = _catalog_set_inputs(catalogs)
    if typed_inputs is None:
        inputs = {
            product: ReplayInput(
                Path(str(value["catalog_dir"])).resolve(),
                str(value["contract_uid"]),
            )
            for product, value in catalogs.items()
        }
        execution_inputs = None
        execution_routes = ()
        aliases={key:key for key in inputs}
        aliases.update({value.expected_contract_uid:key for key,value in inputs.items()})
        ambiguous_aliases = set()
        term_curve_catalogs = ()
        signal_refs = ()
    else:
        inputs, execution_inputs, execution_routes, catalog_set = typed_inputs
        signal_refs = tuple(catalog_set.signal_refs)
        curve_catalogs = {}
        for signal_ref in catalog_set.signal_refs:
            term_ref = signal_ref.term_curve_catalog
            if term_ref is None:
                continue
            catalog_key = str(term_ref.catalog_dir.resolve())
            curve_catalogs.setdefault(catalog_key, term_ref.replay_input())
        term_curve_catalogs = tuple(curve_catalogs.values())
        alias_targets: dict[str, set[str]] = {}

        def add_alias(alias: str, product_ref: str) -> None:
            alias_targets.setdefault(alias, set()).add(product_ref)

        for ref in catalog_set.signal_refs:
            add_alias(ref.product_ref, ref.product_ref)
            add_alias(ref.series_ref, ref.product_ref)
            add_alias(ref.source_product_ref, ref.product_ref)
        for route in catalog_set.execution_routes:
            add_alias(route.contract_uid, route.product_ref)
        aliases = {
            alias: next(iter(products))
            for alias, products in alias_targets.items() if len(products) == 1
        }
        ambiguous_aliases = {
            alias for alias, products in alias_targets.items() if len(products) > 1
        }
    selections=shared.get('product_selections') or {}
    routes={str(row['strategy_id']):row for row in execution_plan.strategy_venue_bindings} if execution_plan else {}
    for consumer in consumers:
        selected=consumer.get('products')
        route=routes.get(consumer['strategy_id'])
        if not selected and route:
            refs=route.get('product_scope_refs') or []
            selected=[path for ref in refs for path in (selections.get(ref,{}).get('paths') or selections.get(ref,{}).get('selected_paths') or [])]
        if selected:
            ambiguous = set(selected) & ambiguous_aliases
            if ambiguous:
                raise ValueError(
                    f"strategy scope is ambiguous across frozen signal products: {sorted(ambiguous)}"
                )
            unknown=set(selected)-set(aliases)
            if unknown:raise ValueError(f'strategy scope has no frozen catalog: {sorted(unknown)}')
            consumer['products']=list(dict.fromkeys(aliases[x] for x in selected))
    # A portable plan's node budget bounds the sum across all catalogs.
    # Do not multiply it by the number of selected products.
    common=dict(inputs=inputs,output_dir=Path(output_dir),max_bars=8,
                max_total_bars=plan.get('max_input_bars'),
                execution_plan=execution_plan,session_calendar=plan.get('session_calendar'),
                execution_inputs=execution_inputs,execution_routes=execution_routes,
                term_curve_catalogs=term_curve_catalogs,
                report_format='full' if report_outputs else 'none',
                report_outputs=report_outputs,
                evaluation_split_date=report_analysis.get('evaluation_split_date'))
    if settlement_pins is not None:
        common["settlement_pins"] = settlement_pins
    adjustment_ratio_overrides = {}
    adjustment_input_metrics = {
        "source_rows": 0, "source_bytes": 0,
        "source_reader_calls": 0, "rust_plan_evaluations": 0,
    }
    if adjustment_operators and signal_refs:
        binding = plan.get("execution_binding") or {}
        if not isinstance(binding, dict):
            raise ValueError("strategy Job has no frozen adjustment source binding")
        adjustment_ratio_overrides, adjustment_input_metrics = factor_planning.build_adjustment_ratio_overrides(
            signal_refs=signal_refs,
            operators=adjustment_operators,
            plans=adjustment_input_plans,
            data_columns=adjustment_data_columns,
            bound_inputs=binding.get("adjustment_inputs") or (),
            reader=adjustment_reader,
            start_date=_run_window_date(window.get("start")),
            end_date=_run_window_date(window.get("end")),
        )
    elif adjustment_data_columns or adjustment_input_plans:
        raise ValueError("frozen adjustment columns require typed signal and source bindings")
    common["adjustment_ratio_overrides"] = adjustment_ratio_overrides
    common["adjustment_input_metrics"] = adjustment_input_metrics
    factor_staging = None
    if FACTOR_SERIES in selected_outputs:
        output_dir.parent.mkdir(parents=True, exist_ok=True)
        factor_staging = Path(staging_scope.enter_context(TemporaryDirectory(
            prefix=".nautilus-factors-", dir=output_dir.parent,
        )))
        common["trace_path"] = factor_staging / FACTOR_SERIES_FILE
        common["trace_max_bytes"] = MAX_FACTOR_ARTIFACT_BYTES
    result = run_strategy_families_replay(**common, strategies=consumers)
    layout = result.pop("factor_layout", None)
    if factor_staging is not None:
        if layout is None:
            raise RuntimeError("native replay did not return the factor series layout")
        result["factor_series"] = write_factor_manifest(factor_staging, layout)
        os.replace(factor_staging, factor_artifact_directory(output_dir))
    if len(consumers) == 1 and isinstance(
        result.get("strategy_output_slots"), dict,
    ):
        consumer = consumers[0]
        strategy_id = str(consumer["strategy_id"])
        slots_by_strategy = result["strategy_output_slots"]
        if strategy_id not in slots_by_strategy:
            raise ValueError("native replay omitted the single strategy output slots")
        slots = slots_by_strategy[strategy_id]
        return {
            **result,
            "factor_roles": sorted(consumer["factor_bindings"]),
            "publications": {
                role: result["slices"] for role in consumer["factor_bindings"]
            },
            "factor_refs": dict(consumer["factor_refs"]),
            "factor_output_slots": slots,
        }
    return result
