"""Frozen Job control plane over one native factor/strategy runtime."""
from __future__ import annotations

from concurrent.futures import CancelledError
from decimal import Decimal
import json
from pathlib import Path
from typing import Any

from server.jobs.report_outputs.native_backtest import MARKET_BARS
from server.services.nautilus_bridge.catalog import same_physical_catalog
from server.services.nautilus_bridge.replay.catalog_replay import (
    _load_input, _verify_catalog_files, preflight_catalogs,
    replay_catalog_batches,
)
from server.services.nautilus_bridge.reports import (
    export_backtest_reports, export_execution_reports,
)
from server.services.nautilus_bridge.strategy_families import (
    CrossSectionalGroup, ThresholdState, validate_factor_roles,
)
from .budgets import MAX_PRECOMPUTED_FACTOR_BYTES, catalog_query_memory_budget
from .input_identity import market_input_digest
from . import family_policy
from . import factor_planning

_SCHEDULED_FACTOR_ROLES = frozenset({"signal", "ranking", "screen", "sizing"})

def run_strategy_families_replay(*,inputs,strategies,output_dir,max_bars=8,execution_plan=None,
    max_total_bars=None,session_calendar=None,batch_minutes=20,trace_path=None,
    trace_max_bytes=None,
    inspect_outputs=False,execution_inputs=None,execution_routes=(),factor_mode=None,
    signal_schedule=None,
    term_curve_events=(),term_curve_catalogs=(),adjustment_ratio_overrides=None,
    adjustment_input_metrics=None,query_memory_limit_bytes=None,input_transport="catalog",
    max_batch_bars=250_000,report_format=None,bypass_engine_logging=False,
    evaluation_split_date=None, report_outputs=frozenset(), settlement_pins=None,
    expected_market_inputs_sha256=None, check_cancelled=None):
    """One Catalog replay and CSE Actor for every compatible native consumer."""
    if report_format is None:
        report_format = "full" if report_outputs else "none"
    else:
        report_format = str(report_format).strip().lower()
    if report_format not in {"full", "execution", "none"}:
        raise ValueError("report_format must be 'full', 'execution', or 'none'")
    if (report_format == "full") != bool(report_outputs):
        raise ValueError("native report export requires explicit output requests")
    from nautilus_trader import _libnautilus as native
    attach_factor_family = native.attach_factor_family
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig, DataEngineConfig, LoggerConfig
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import AccountType,Currency,Money,OmsType,TraderId,Venue
    if not strategies:raise ValueError('at least one native strategy is required')
    if execution_plan is not None:
        frozen_mode = str(execution_plan.factor_mode)
        if factor_mode is not None and str(factor_mode) != frozen_mode:
            raise ValueError("factor_mode differs from the frozen RunSpec")
        factor_mode = frozen_mode
        frozen_schedule = getattr(execution_plan, "signal_schedule", None)
        if frozen_schedule is not None:
            frozen_schedule = frozen_schedule.manifest()
        if signal_schedule is not None and signal_schedule != frozen_schedule:
            raise ValueError("signal_schedule differs from the frozen RunSpec")
        signal_schedule = frozen_schedule
    else:
        factor_mode = str(factor_mode or "incremental").strip().lower()
    if factor_mode not in {"precomputed", "incremental"}:
        raise ValueError("factor_mode must be 'precomputed' or 'incremental'")
    term_curve_events = tuple(term_curve_events)
    term_curve_catalogs = tuple(term_curve_catalogs)
    products=tuple(inputs)
    product_index=None
    seen=set();native_ids=set();roots={};role_refs={};consumer_output_refs={};consumers=[];scopes={}
    for strategy in strategies:
        identity=str(strategy['strategy_id'])
        if not identity or identity in seen:raise ValueError('duplicate or empty strategy id')
        seen.add(identity)
        native_id=identity if '-' in identity else identity+'-000'
        if native_id in native_ids:raise ValueError('strategy ids collide after Nautilus normalization')
        native_ids.add(native_id)
        bindings=strategy['factor_bindings'];refs=strategy['factor_refs']
        if set(bindings) != set(refs):
            raise ValueError("factor roles must exactly bind frozen refs")
        if isinstance(strategy["family"], CrossSectionalGroup):
            kind = "cross_sectional_group"
        elif isinstance(strategy["family"], ThresholdState):
            kind = "threshold"
        else:
            raise ValueError("unsupported native strategy family")
        validate_factor_roles(kind, bindings)
        for role,expr in bindings.items():
            ref=str(refs[role])
            if not ref.startswith('factor:v2:'):raise ValueError('factor roles must use frozen factor:v2 refs')
            if ref in roots and roots[ref].semantic_fingerprint()!=expr.semantic_fingerprint():
                raise ValueError('one frozen factor ref resolved to conflicting expressions')
            roots[ref]=expr
        output_refs = dict(refs)
        if (
            isinstance(strategy['family'], CrossSectionalGroup)
            and strategy['family'].allocation_policy == "inverse_volatility"
        ):
            lookback = strategy['family'].volatility_lookback
            volatility = family_policy._family_volatility_expression(lookback)
            volatility_ref = f"internal:nautilus-family-volatility:{lookback}:v1"
            existing = roots.get(volatility_ref)
            if existing is not None and existing.semantic_fingerprint() != volatility.semantic_fingerprint():
                raise ValueError("internal family volatility binding conflicts with a frozen factor")
            roots[volatility_ref] = volatility
            output_refs["_volatility"] = volatility_ref
        role_refs[identity]=refs
        consumer_output_refs[identity]=output_refs
        selected=strategy.get('products')
        chosen=products if selected is None else tuple(selected)
        if not chosen:raise ValueError('strategy product scope must not be empty')
        if isinstance(strategy['family'], CrossSectionalGroup):
            has_screen = 'screen' in bindings
            needs_screen = strategy['family'].screen_rule != 'disabled'
            if has_screen != needs_screen:
                raise ValueError(
                    "cross-sectional screen rule and frozen screen factor role must be configured together"
                )
            if 'sizing' in bindings and strategy['family'].allocation_policy != 'factor_sizing':
                raise ValueError(
                    "sizing factor role requires allocation_policy='factor_sizing'"
                )
        if selected is None:
            product_indices=list(range(len(products)))
        else:
            if product_index is None:
                product_index={product:index for index,product in enumerate(products)}
            chosen_set=set(chosen)
            if len(chosen_set)!=len(chosen) or any(product not in product_index for product in chosen):
                raise ValueError('strategy product scope is outside frozen inputs')
            product_indices=[product_index[product] for product in chosen]
        scopes[identity]=chosen
        consumer = dict(
            strategy_id=native_id,
            rule=family_policy._family_rule(strategy['family']),
            product_indices=product_indices,
        )
        if isinstance(strategy['family'], CrossSectionalGroup):
            consumer["sizing_transform"] = strategy['family'].sizing_transform
            consumer["volatility_lookback"] = strategy['family'].volatility_lookback
            consumer["volatility_warmup"] = strategy['family'].volatility_warmup
        consumer["quantity_rounding_policy"] = strategy['family'].quantity_rounding_policy
        consumers.append(consumer)
    opened={product:_load_input(item) for product,item in inputs.items()}
    execution_routes = tuple(execution_routes)
    execution_opened = opened
    if execution_inputs is not None:
        used_products = {
            str(product) for strategy_scope in scopes.values()
            for product in strategy_scope
        }
        routes_by_product: dict[str, list[dict[str, Any]]] = {}
        for route in execution_routes:
            routes_by_product.setdefault(str(route["product_ref"]), []).append(route)
        missing_routes = used_products - set(routes_by_product)
        if missing_routes:
            raise ValueError(
                "strategy product scope has no physical execution route: "
                + ", ".join(sorted(missing_routes))
            )
        execution_routes = tuple(
            route for route in execution_routes
            if str(route["product_ref"]) in used_products
        )
        used_catalog_keys = {
            str(route["execution_catalog_key"]) for route in execution_routes
        }
        execution_opened = {
            key: _load_input(item) for key, item in execution_inputs.items()
            if str(key) in used_catalog_keys
        }
    engine_opened = {}
    for row in (*opened.values(), *execution_opened.values()):
        folder, _catalog, receipt, instrument = row
        instrument_id = str(instrument.id)
        existing = engine_opened.setdefault(instrument_id, row)
        if existing[0] != folder and not same_physical_catalog(existing[2], receipt):
            raise ValueError(
                f"multiple frozen catalog sources provide different tapes for execution instrument {instrument_id}"
            )
    replay_rows = tuple(engine_opened.values())
    # One native market stream per instrument. Source-specific route receipts
    # still refer to their selected catalogs.
    input_cap = max_bars * len(replay_rows) if max_total_bars is None else max_total_bars
    preflight_catalogs(replay_rows, max_input_bars=input_cap)
    precompute_max_rows = sum(int(row[2]["selected_count"]) for row in opened.values())
    product_indices = {str(product): index for index, product in enumerate(products)}
    native_routes = []
    route_provenance = []
    for route in execution_routes:
        product_ref = str(route["product_ref"])
        if product_ref not in product_indices:
            raise ValueError("execution route references a product outside signal inputs")
        catalog_key = route.get("execution_catalog_key")
        if catalog_key is not None:
            execution_row = execution_opened.get(str(catalog_key))
            if execution_row is None:
                raise ValueError("execution route references an unstaged physical catalog")
            instrument_id = str(execution_row[3].id)
            execution_bar_type = str(execution_row[2].get("bar_type") or "") or None
        else:
            instrument_id = str(route["execution_instrument_id"])
            execution_bar_type = route.get("execution_bar_type")
            if execution_bar_type is None:
                signal_row = opened.get(str(products[product_indices[product_ref]]))
                if signal_row is not None and str(signal_row[3].id) == instrument_id:
                    execution_bar_type = signal_row[2].get("bar_type")
        effective_at_ns = int(route["effective_at_ns"])
        observed_at_ns = int(route["observed_at_ns"])
        native_routes.append({
            "signal_index": product_indices[product_ref],
            "execution_instrument_id": instrument_id,
            "execution_bar_type": execution_bar_type,
            "effective_at_ns": effective_at_ns,
            "observed_at_ns": observed_at_ns,
            "mapping_ref": str(route["mapping_ref"]),
        })
        route_provenance.append({
            **{key: str(value) for key, value in route.get("identity", {}).items()},
            "product_ref": product_ref,
            "execution_instrument_id": instrument_id,
            "execution_bar_type": execution_bar_type,
            "effective_at_ns": effective_at_ns,
            "observed_at_ns": observed_at_ns,
            "mapping_ref": str(route["mapping_ref"]),
            "availability_basis": str(route.get("availability_basis") or ""),
        })
    if native_routes:
        family_policy._validate_route_exclusivity(
            [
                {
                    **route,
                    "product_ref": str(products[int(route["signal_index"])]),
                }
                for route in native_routes
            ],
            scopes,
        )
    source_freq=factor_planning._source_frequency(opened)
    spec,slots=factor_planning._compile_frozen_roots(
        roots, products, session_calendar,
        source_freq=source_freq,
        factor_mode=factor_mode,
    )
    scheduled_slots = slots
    if signal_schedule is not None:
        scheduled_refs = [
            ref
            for output_refs in consumer_output_refs.values()
            for role, ref in output_refs.items()
            if role in _SCHEDULED_FACTOR_ROLES
        ]
        spec, scheduled_slots = factor_planning._append_signal_schedule_outputs(
            spec, slots, scheduled_refs, signal_schedule, session_calendar,
            source_freq=source_freq,
        )
    if (term_curve_events or term_curve_catalogs) and not spec.get("term_columns"):
        raise ValueError("term-curve snapshots were supplied to a plan without term operators")
    if term_curve_events and term_curve_catalogs:
        raise ValueError("term-curve events and source catalogs cannot be mixed")
    if spec.get("term_columns") and not (term_curve_events or term_curve_catalogs):
        raise ValueError("term-curve factors require source snapshots in the frozen replay inputs")
    additional_catalogs = ()
    if term_curve_events:
        import tempfile
        from ..term_curve_data import register_term_curve_snapshot_type, write_term_curve_catalog

        register_term_curve_snapshot_type()
        term_curve_tmp = tempfile.TemporaryDirectory(prefix="tr-term-curve-")
        additional_catalogs = (write_term_curve_catalog(term_curve_events, term_curve_tmp.name),)
    elif term_curve_catalogs:
        required_columns = set(map(str, spec["term_columns"]))
        covered_products = set()
        for item in term_curve_catalogs:
            if item.get("type_name") != "FactorTermCurveSnapshot":
                raise ValueError("term curve catalog has an unsupported Nautilus custom type")
            receipt = item.get("receipt") or {}
            _verify_catalog_files(Path(item["root"]).resolve(strict=True), receipt)
            if any(row["type_name"] != item["type_name"] for row in receipt["catalog_files"]):
                raise ValueError("term-curve catalog file type differs from its frozen identity")
            columns = set(map(str, item.get("columns", ())))
            if not required_columns <= columns:
                raise ValueError("source term curve catalog omits a frozen factor column")
            covered_products.update(map(str, item.get("product_refs", ())))
        if not set(map(str, products)) <= covered_products:
            raise ValueError("source term curve catalogs do not cover every frozen signal product")
        additional_catalogs = term_curve_catalogs
    if additional_catalogs:
        from ..term_curve_data import register_term_curve_snapshot_type

        register_term_curve_snapshot_type()
    from alpha.factor.compiler.inspect import scope_plan_outputs
    requests=[];requested_roles=[]
    for consumer,strategy in zip(consumers,strategies,strict=True):
        identity = str(strategy['strategy_id'])
        for role,ref in consumer_output_refs[identity].items():
            role_slots = scheduled_slots if role in _SCHEDULED_FACTOR_ROLES else slots
            requests.append((role_slots[ref], consumer["product_indices"]))
            requested_roles.append((identity,role))
    spec,scoped_slots=scope_plan_outputs(spec,requests,len(products))
    from ..warmup import bind_observed_source_clock, require_observed_clock_runtime
    spec = bind_observed_source_clock(spec, {str(p): row[2] for p, row in opened.items()})
    require_observed_clock_runtime(spec, native)
    strategy_slots={identity:{} for identity in consumer_output_refs}
    for (identity,role),slot in zip(requested_roles,scoped_slots,strict=True):strategy_slots[identity][role]=slot
    for consumer,strategy in zip(consumers,strategies,strict=True):
        identity = str(strategy['strategy_id'])
        consumer['signal_output']=strategy_slots[identity]['signal']
        if isinstance(strategy['family'], ThresholdState):
            for role in ("entry", "exit"):
                if role in strategy_slots[identity]:
                    consumer[f"{role}_output"] = strategy_slots[identity][role]
        elif isinstance(strategy['family'], CrossSectionalGroup):
            consumer['ranking_output'] = strategy_slots[identity].get(
                'ranking', consumer['signal_output'],
            )
            if 'sizing' in strategy_slots[identity]:
                consumer['sizing_output'] = strategy_slots[identity]['sizing']
            if '_volatility' in strategy_slots[identity]:
                consumer['volatility_output'] = strategy_slots[identity]['_volatility']
        if 'screen' in strategy_slots[identity]:
            consumer['screen_output']=strategy_slots[identity]['screen']
    warmup=None
    if execution_plan is not None:
        from ..warmup import freeze_warmup_settings,resolve_run_warmup
        warmup=resolve_run_warmup(spec,{str(p):row[2] for p,row in opened.items()},
            policy=execution_plan.factor_warmup or freeze_warmup_settings(),
            trading_start_utc=execution_plan.start_utc,end_utc=execution_plan.end_utc)
        for consumer in consumers:consumer['trading_start_ns']=warmup['trading_start_ns']
    instruments=[row[3] for row in engine_opened.values()]
    if native_routes:
        route_instruments: dict[str, set[str]] = {}
        for route in native_routes:
            product_ref = products[int(route["signal_index"])]
            route_instruments.setdefault(str(product_ref), set()).add(
                str(route["execution_instrument_id"]),
            )
        by_strategy = {}
        for identity, scope in scopes.items():
            ids = set().union(*(route_instruments.get(str(product), set()) for product in scope))
            if not ids:
                raise ValueError(f"strategy {identity} has no physical execution routes")
            by_strategy[identity] = [
                row[3] for row in engine_opened.values()
                if str(row[3].id) in ids
            ]
    else:
        by_strategy={identity:[opened[p][3] for p in scope] for identity,scope in scopes.items()}
    settlement = None
    if execution_plan is not None:
        from .settlement import resolve_settlement_instruments

        settlement = resolve_settlement_instruments(
            execution_plan, by_strategy, replay_rows, settlement_pins,
        )
    elif settlement_pins is not None:
        raise ValueError("settlement pins require a frozen execution plan")
    signal_bar_types, bar_subscription_params_json, bar_input_streams_json, adjustment_instruments = factor_planning._native_signal_bar_inputs(
        opened, spec, execution_opened, execution_routes,
        adjustment_ratio_overrides=adjustment_ratio_overrides,
    )
    market_inputs_sha256 = market_input_digest(
        opened, execution_opened, execution_routes, route_provenance, additional_catalogs,
        bar_types=signal_bar_types, subscription_params=bar_subscription_params_json,
        field_streams=bar_input_streams_json,
    )
    if (
        expected_market_inputs_sha256 is not None
        and expected_market_inputs_sha256 != market_inputs_sha256
    ):
        raise ValueError("native market inputs differ from the previous Job attempt")

    def build_engine():
        if execution_plan is not None:
            result, result_venue = family_policy._build_strategy_family_engine(
                execution_plan, instruments, by_strategy=by_strategy,
                bypass_logging=bypass_engine_logging,
                settlement_eligibility=settlement.eligibility if settlement else None,
            )
            execution_ids = {
                str(instrument.id)
                for rows in by_strategy.values() for instrument in rows
            }
            for row in opened.values():
                if str(row[3].id) not in execution_ids:
                    result.add_instrument(row[3])
            existing_ids = {str(instrument.id) for instrument in instruments}
            existing_ids.update(str(row[3].id) for row in opened.values())
            for instrument in adjustment_instruments:
                if str(instrument.id) not in existing_ids:
                    result.add_instrument(instrument)
                    existing_ids.add(str(instrument.id))
            return result, result_venue
        from nautilus_trader.common import CacheConfig, LogLevel

        from ..engine_factory import REPLAY_BAR_CACHE_CAPACITY
        result=BacktestEngine(config=BacktestEngineConfig(
            trader_id=TraderId.from_str('TR-STRATEGY-001'),
            cache=CacheConfig(bar_capacity=REPLAY_BAR_CACHE_CAPACITY),
            # Historical replay is event-driven: a roll-adjusted stream must
            # not invent bars during gaps in its source catalog.
            data_engine=DataEngineConfig(time_bars_build_with_no_updates=False),
            bypass_logging=bypass_engine_logging,
            logging=LoggerConfig(stdout_level=LogLevel.WARNING, bypass_logging=bypass_engine_logging),
        ))
        result_venue=Venue('CFFEX')
        result.add_venue(venue=result_venue,oms_type=OmsType.HEDGING if len(strategies)>1 else OmsType.NETTING,
            account_type=AccountType.MARGIN,base_currency=Currency.from_str('CNY'),
            starting_balances=[Money.from_str('1000000 CNY')],
            fee_model=MakerTakerFeeModel(maker_rate=Decimal(0),taker_rate=Decimal(0)))
        for instrument in instruments:result.add_instrument(instrument)
        for instrument in adjustment_instruments:result.add_instrument(instrument)
        return result, result_venue

    from .factor_precompute import precompute_factor_series

    precomputed = precompute_factor_series(
        factor_mode=factor_mode,
        build_engine=build_engine,
        spec=spec,
        products=products,
        signal_bar_types=signal_bar_types,
        session_calendar=session_calendar,
        bar_subscription_params_json=bar_subscription_params_json,
        bar_input_streams_json=bar_input_streams_json,
        opened=opened,
        replay_rows=replay_rows,
        input_cap=input_cap,
        max_rows=precompute_max_rows,
        query_memory_limit_bytes=query_memory_limit_bytes,
        input_transport=input_transport,
        batch_minutes=batch_minutes,
        max_batch_bars=max_batch_bars,
        additional_catalogs=additional_catalogs,
        check_cancelled=check_cancelled,
    )
    if check_cancelled is not None:
        check_cancelled()
    precomputed_series = precomputed.series

    engine,venue=build_engine()
    try:
        runtime=attach_factor_family(engine=engine,plan_json=json.dumps(spec),products=list(map(str,products)),
            bar_types=signal_bar_types,consumers_json=json.dumps(consumers),
            calendar_json=json.dumps([(x.start_ns,x.end_ns) for x in session_calendar.sessions] if session_calendar else []),
            trace_path=None if trace_path is None else str(trace_path),
            trace_max_bytes=trace_max_bytes,
            execution_routes_json=json.dumps(native_routes),precomputed=precomputed_series,
            bar_subscription_params_json=bar_subscription_params_json,
            bar_input_streams_json=bar_input_streams_json)
        try:
            trading_memory_limit_bytes = (
                catalog_query_memory_budget(len(replay_rows))
                if query_memory_limit_bytes is None
                else query_memory_limit_bytes
            )
            replay=replay_catalog_batches(engine,replay_rows,max_input_bars=input_cap,
                batch_minutes=batch_minutes,
                query_memory_limit_bytes=trading_memory_limit_bytes,
                input_transport=input_transport,
                max_batch_bars=max_batch_bars,
                daily_settlement_instrument_ids=settlement.enabled_ids if settlement else (),
                check_cancelled=check_cancelled,
                additional_catalogs=(
                    () if factor_mode == "precomputed" else additional_catalogs
                ))
        except CancelledError:
            raise
        except Exception:
            runtime.raise_if_failed();raise
        runtime.ensure_success()
        if check_cancelled is not None:
            check_cancelled()
        strategy_runtime_ids = dict(runtime.consumer_strategy_ids)
        reports = None
        if report_format == "full":
            market_catalogs = {}
            if MARKET_BARS in report_outputs:
                execution_ids = {str(item.id) for items in by_strategy.values() for item in items}
                market_catalogs = {
                    str(row[3].id): row for row in replay_rows
                    if str(row[3].id) in execution_ids and row[2].get("contract_uid")
                }
            reports = export_backtest_reports(
                engine, Path(output_dir), venue=venue,
                performance_window=warmup,
                evaluation_split_date=evaluation_split_date,
                strategy_runtime_ids=strategy_runtime_ids,
                output_requests=report_outputs, market_catalogs=market_catalogs.values(),
                market_inputs_sha256=market_inputs_sha256,
            )
        elif report_format == "execution":
            diagnostics = {"cached_positions": engine.cache.positions_total_count()}
            reports = export_execution_reports(engine, Path(output_dir))
            reports = {**reports, **diagnostics}
        public_strategy_slots = {
            identity: {
                role: slot for role, slot in outputs.items()
                if not role.startswith("_")
            }
            for identity, outputs in strategy_slots.items()
        }
        latest={identity:{role:runtime.latest_output(slot) for role,slot in outputs.items()} for identity,outputs in public_strategy_slots.items()} if inspect_outputs else {}
        factor_layout = None
        if trace_path is not None and trace_max_bytes is not None:
            factor_layout = {
                "rows": runtime.slice_count,
                "market_inputs_sha256": market_inputs_sha256,
                "execution_routes": [
                    {
                        "product": str(products[route["signal_index"]]),
                        "instrument_id": route["execution_instrument_id"],
                        "available_at_ns": str(max(route["effective_at_ns"], route["observed_at_ns"])),
                    }
                    for route in native_routes
                ] if native_routes else [
                    {"product": str(product), "instrument_id": str(row[3].id), "available_at_ns": "0"}
                    for product, row in opened.items()
                ],
                "products": list(map(str, products)),
                "output_count": len(spec["outputs"]),
                "strategy_outputs": {
                    identity: {
                        "products": list(map(str, scopes[identity])),
                        "roles": {
                            role: {"slot": slot, "factor_ref": role_refs[identity][role]}
                            for role, slot in outputs.items()
                        },
                    }
                    for identity, outputs in public_strategy_slots.items()
                },
            }
        return dict(market_inputs_sha256=market_inputs_sha256,factor_layout=factor_layout,warmup=warmup,latest_outputs=latest,engine='nautilus_trader',products=sorted(map(str,products)),**replay,slices=runtime.slice_count,
            factor_plan_nodes=runtime.node_count,factor_actors=1,strategy_publications=runtime.consumer_counts,
            python_factor_bar_callbacks=0,rank_passes=runtime.rank_passes,
            factor_mode=factor_mode,factor_precompute_passes=precomputed.passes,
            trading_replay_passes=1,precomputed_factor_rows=precomputed.rows,
            precomputed_factor_bytes=precomputed.bytes,
            precomputed_factor_byte_budget=(
                MAX_PRECOMPUTED_FACTOR_BYTES if factor_mode == "precomputed" else 0
            ),
            factor_precompute_replay=precomputed.replay,
            strategy_output_slots=public_strategy_slots,
            strategy_factor_refs=role_refs,strategy_runtime_ids=strategy_runtime_ids,
            execution_route_count=len(native_routes),execution_route_provenance=tuple(route_provenance),
            adjustment_input_metrics=dict(adjustment_input_metrics or {}),
            orders=engine.cache.orders_total_count(),reports=reports)
    finally:
        engine.dispose()
