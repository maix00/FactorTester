"""Frozen Job control plane over one native factor/strategy runtime."""
from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from server.services.nautilus_bridge.backtest_runner import (
    _load_input, ReplayInput, SignalReplayInput, preflight_catalogs,
    replay_catalog_batches,
)
from server.services.nautilus_bridge.reports import export_backtest_reports
from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup, ThresholdState
from tools.data.types.time_freq import DataFreq

MAX_PRECOMPUTED_FACTOR_BYTES = 256 * 1024 * 1024
MAX_CONTINUOUS_FUTURE_PARAMS_BYTES = 8 * 1024 * 1024
MIN_CATALOG_QUERY_MEMORY_BYTES = 128 * 1024 * 1024
MAX_CATALOG_QUERY_MEMORY_BYTES = 256 * 1024 * 1024
CATALOG_QUERY_MEMORY_BYTES_PER_SOURCE = 12 * 1024 * 1024


def _catalog_query_memory_budget(source_count: int) -> int:
    """Bound Nautilus/DataFusion's per-source query budget for a replay pass."""
    if isinstance(source_count, bool) or not isinstance(source_count, int) or source_count < 1:
        raise ValueError("catalog query memory budget requires at least one source")
    return min(
        MAX_CATALOG_QUERY_MEMORY_BYTES,
        max(
            MIN_CATALOG_QUERY_MEMORY_BYTES,
            source_count * CATALOG_QUERY_MEMORY_BYTES_PER_SOURCE,
        ),
    )


def _frozen_shared_plan(bindings, refs, products, calendar, *, factor_mode=None):
    if not bindings or set(refs) != set(bindings) or "signal" not in bindings:
        raise ValueError("factor roles must exactly bind frozen refs and include signal")
    expressions = {}
    for role, expression in bindings.items():
        ref = refs[role]
        if ref in expressions and expressions[ref].semantic_fingerprint() != expression.semantic_fingerprint():
            raise ValueError("one frozen factor ref resolved to conflicting expressions")
        expressions[ref] = expression
    spec,output_by_ref=_compile_frozen_roots(
        expressions, products, calendar,
        factor_mode=factor_mode,
    )
    return spec, {role: output_by_ref[ref] for role, ref in refs.items()}


def _compile_frozen_roots(
    expressions, products, calendar, *, source_freq=DataFreq.MIN1,
    factor_mode=None,
):
    from tools.factors.expr.streaming.rust_incremental import shared_factor_plan_spec
    from tools.data.types import DataColumn

    spec,_=shared_factor_plan_spec(
        expressions, products, source_freq=source_freq,
        session_calendar=calendar,
        factor_mode=factor_mode,
    )
    if not spec["columns"]:
        # Term-only and constant-only factors still advance on Nautilus Bar
        # clocks. Bind one clock field without making it a factor dependency.
        spec["columns"] = ["CLOSE"]
        spec["column_refs"] = [None]
        spec["column_reuse_policies"] = [None]
        spec["column_streams"] = [-1]
    aliases = {
        "O": "OPEN", "OPEN_ADJUSTED": "OPEN", "OA": "OPEN",
        "H": "HIGH", "HIGH_ADJUSTED": "HIGH", "HA": "HIGH",
        "L": "LOW", "LOW_ADJUSTED": "LOW", "LA": "LOW",
        "C": "CLOSE", "CLOSE_ADJUSTED": "CLOSE", "CA": "CLOSE",
        "V": "VOLUME",
    }
    supported = {"OPEN", "HIGH", "LOW", "CLOSE", "VOLUME"}
    native_fields = []
    for name, reference in zip(
        spec["columns"], spec.get("column_refs", [None] * len(spec["columns"])),
        strict=True,
    ):
        value = name
        if reference is not None:
            token = str(
                reference.get("native_column")
                or reference.get("factor_name_token")
                or reference.get("source_column")
                or name
            ).upper()
            value = aliases.get(token, token)
        else:
            value = aliases.get(str(value).upper(), str(value).upper())
        if value not in supported:
            raise ValueError(
                f"factor input {name!r} has no Nautilus Bar field mapping; "
                "declare a source adapter that projects this value into OHLCV"
            )
        native_fields.append(value)
    spec["columns"] = native_fields
    return spec,{ref:i for i,ref in enumerate(expressions)}


def _append_signal_schedule_outputs(spec, slots, factor_refs, schedule, calendar):
    """Append Alpha Signal nodes on the frozen trading-session event clock."""
    if hasattr(schedule, "manifest"):
        schedule = schedule.manifest()
    if not isinstance(schedule, dict):
        raise ValueError("frozen signal schedule must be an object")
    sessions = tuple(getattr(calendar, "sessions", ()))
    if not sessions:
        raise ValueError("frozen signal schedule requires a source-backed session calendar")
    try:
        import pandas as pd

        frequency = str(schedule.get("frequency"))
        parse_frequency = (
            frequency[:-1] + "D" if frequency.lower().endswith("d") else frequency
        )
        interval = int(pd.Timedelta(parse_frequency).value)
    except (TypeError, ValueError) as error:
        raise ValueError("frozen signal frequency must be a positive fixed duration") from error
    if interval <= 0:
        raise ValueError("frozen signal frequency must be a positive fixed duration")
    basepoint = str(schedule.get("basepoint") or "last")
    anchor = str(schedule.get("scope_anchor") or "end")
    if basepoint not in {"last", "first"} or anchor not in {"start", "end"}:
        raise ValueError("frozen signal schedule has an unsupported basepoint or anchor")
    if schedule.get("daily_basepoint") not in (None, "") or schedule.get("end_session_skip"):
        raise ValueError("frozen signal schedule includes an unsupported session override")

    calendar_rows = []
    for session in sessions:
        start, end = int(session.start_ns), int(session.end_ns)
        if end <= start:
            raise ValueError("frozen signal calendar contains an invalid session")
        first = (
            end - ((end - start) // interval) * interval
            if anchor == "end" else -(-start // interval) * interval
        )
        calendar_rows.append([start, end, first])

    wrapped: dict[int, int] = {}
    for ref in dict.fromkeys(factor_refs):
        if ref not in slots:
            raise ValueError(f"signal schedule references an unknown factor output: {ref}")
        source_slot = slots[ref]
        if source_slot in wrapped:
            slots[ref] = wrapped[source_slot]
            continue
        node = {
            "kind": "signal",
            "child": spec["outputs"][source_slot],
            "signal_ns": interval,
            "basepoint": basepoint,
            "scope_anchor": anchor,
            "include_current": True,
            "partial": "drop",
            "sessions": calendar_rows,
        }
        output_slot = len(spec["outputs"])
        spec["nodes"].append(node)
        spec.setdefault("keys", []).append(json.dumps(node, sort_keys=True))
        spec["outputs"].append(len(spec["nodes"]) - 1)
        wrapped[source_slot] = output_slot
        slots[ref] = output_slot
    return spec, slots


def _source_frequency(opened):
    """Use the frozen catalog clocks, never assume that a Bar is one minute."""
    import pandas as pd
    from nautilus_trader.model import BarType

    intervals = set()
    for product, row in opened.items():
        bar_type = BarType.from_str(str(row[2]['bar_type']))
        if not bar_type.spec.is_time_aggregated():
            raise ValueError(f'{product}: factor replay requires a time-aggregated Bar type')
        intervals.add(int(bar_type.spec.get_interval_ns()))
    if len(intervals) != 1 or next(iter(intervals)) <= 0:
        raise ValueError('shared factor replay requires a single positive Bar frequency')
    return DataFreq(pd.Timedelta(next(iter(intervals)), unit='ns'))


def _native_signal_bar_inputs(
    opened, plan, execution_opened, execution_routes, *,
    adjustment_ratio_overrides: dict[str, dict] | None = None,
):
    """Bind each frozen input column to its own receipt-bound Bar stream."""
    from nautilus_trader.model import (
        BarType, FuturesContract, InstrumentId, Symbol, Venue,
    )
    from alpha.factor.adjustment import ContinuousAdjustmentOperator

    operators = tuple(plan.get("adjustment_operators") or ())
    column_streams = tuple(plan.get("column_streams") or ())
    column_refs = tuple(plan.get("column_refs") or (None,) * len(plan.get("columns") or ()))
    reuse_policies = tuple(
        plan.get("column_reuse_policies") or (None,) * len(plan.get("columns") or ())
    )
    column_count = len(plan.get("columns") or ())
    if column_streams and len(column_streams) != len(plan.get("columns") or ()):
        raise ValueError("factor plan column-to-adjustment stream map is malformed")
    if len(column_refs) != column_count or len(reuse_policies) != column_count:
        raise ValueError("factor plan source column identity map is malformed")
    if not column_streams:
        column_streams = (-1,) * column_count
    if any(stream < -1 or stream >= len(operators) for stream in column_streams):
        raise ValueError("factor plan references an unknown adjustment stream")
    stream_count = len(operators) + 1

    from tools.data.types import DataColumnRef
    from tools.factors.alpha_plan import _bundle_adjustment_policy_matches

    def canonical_source_ref(value: object) -> str:
        text = str(value or "").strip()
        return text.removeprefix("product:")

    def source_matches(reference: DataColumnRef, receipt: dict[str, Any]) -> bool:
        expected_identity = {
            "bundle_id": reference.bundle_id,
            "bundle_version": reference.bundle_version,
            "bundle_fingerprint": reference.bundle_fingerprint,
            "member_id": reference.member_id,
            "source_manager_id": reference.authority,
            "source_node_id": reference.node_id,
            "source_installation_ref": reference.installation_ref,
        }
        if any(receipt.get(key) != value for key, value in expected_identity.items()):
            return False
        if reference.series_ref:
            product_identity = canonical_source_ref(reference.product_ref)
            series_identity = canonical_source_ref(reference.series_ref)
            if (series_identity != product_identity
                    and not series_identity.startswith(product_identity + "::")):
                return False
            return series_identity == canonical_source_ref(receipt.get("series_ref"))
        return canonical_source_ref(reference.product_ref) == canonical_source_ref(
            receipt.get("source_product_ref"),
        )

    product_field_streams: list[int] = []
    matched_source_columns = [False] * column_count
    for _product, row in opened.items():
        receipt = row[2]
        for index, stream in enumerate(column_streams):
            target_stream = 0 if stream < 0 else stream + 1
            reference_value = column_refs[index]
            if reference_value is not None:
                reference = DataColumnRef.from_value(reference_value)
                if not source_matches(reference, receipt):
                    product_field_streams.append(stream_count)
                    continue
                matched_source_columns[index] = True
                reuse_policy = reuse_policies[index]
                if reuse_policy is not None:
                    if not _bundle_adjustment_policy_matches(reuse_policy, reference):
                        raise ValueError(
                            "precomputed Bundle column does not match its factor adjustment operator"
                        )
                    receipt_policy = receipt.get("adjustment_policy") or {}
                    expected_policy = {
                        key: value for key, value in reuse_policy.items()
                        if key not in {"reuse_source_data", "state"}
                    }
                    if any(
                        (None if receipt_policy.get(key) is None else str(receipt_policy.get(key)))
                        != (None if value is None else str(value))
                        for key, value in expected_policy.items()
                    ):
                        raise ValueError(
                            "signal receipt adjustment differs from the opted-in factor column"
                        )
            product_field_streams.append(target_stream)
    if any(reference is not None and not matched_source_columns[index]
           for index, reference in enumerate(column_refs)):
        raise ValueError(
            "a frozen Bundle factor column has no matching signal input identity"
        )

    operators = tuple(
        ContinuousAdjustmentOperator.from_value(item).manifest()
        for item in operators
    )
    bar_types = []
    subscription_params = []
    adjustment_instruments = []
    execution_instrument_by_product = {}
    execution_by_id = {
        str(item[3].id): item[3] for item in execution_opened.values()
    }
    for route in execution_routes:
        product_ref = str(route.get("product_ref") or "")
        catalog_key = route.get("execution_catalog_key")
        physical = execution_opened.get(str(catalog_key)) if catalog_key is not None else None
        instrument = physical[3] if physical is not None else execution_by_id.get(
            str(route.get("execution_instrument_id") or ""),
        )
        if instrument is not None and product_ref not in execution_instrument_by_product:
            execution_instrument_by_product[product_ref] = instrument
    for product, row in opened.items():
        receipt = row[2]
        raw_type = receipt.get("continuous_future_bar_type") or receipt.get("bar_type")
        if not isinstance(raw_type, str) or not raw_type:
            raise ValueError(f"{product}: signal receipt has no frozen Nautilus Bar type")
        bar_type = BarType.from_str(raw_type)
        expected_instrument = receipt.get("instrument_id")
        if str(bar_type.instrument_id) != str(expected_instrument):
            raise ValueError(f"{product}: adjustment Bar type changed the signal instrument identity")

        params = receipt.get("continuous_future_subscription_params") or {}
        if not isinstance(params, dict):
            raise ValueError(f"{product}: continuous future subscription params must be an object")
        if params and not receipt.get("continuous_future_bar_type") and not operators:
            raise ValueError(
                f"{product}: native adjustment params require a frozen continuous_future_bar_type"
            )
        product_bar_types = [bar_type]
        product_params = [params]
        for operator_index, manifest in enumerate(operators):
            operator = ContinuousAdjustmentOperator.from_value(manifest)
            mode = operator.nautilus_mode()
            if mode is None:
                raise ValueError(f"{product}: raw adjustment operator was not collapsed to the source stream")
            selector = f"{operator.ratio_numerator}|{operator.ratio_denominator}"
            transitions = []
            route_observations = tuple(receipt.get("route_observations", ()))
            first_route = route_observations[0] if route_observations else None
            if first_route is None and receipt.get("contract_uid"):
                first_route = {
                    "contract_uid": receipt["contract_uid"],
                    "instrument_id": receipt.get("instrument_id"),
                    "effective_at_ns": receipt.get("first_event_ns"),
                }
            if isinstance(first_route, dict) and first_route.get("instrument_id"):
                # Nautilus needs an initial segment before any roll transition;
                # otherwise it buffers the ordinary signal Bars while waiting
                # for the synthetic continuous stream. This is the identity
                # adjustment for the first contract in the selected window.
                identity_price = "1" if operator.method == "ratio" else "0"
                transitions.append({
                    "transition_time_ns": int(first_route["effective_at_ns"]),
                    "pre_instrument_id": str(first_route["instrument_id"]),
                    "post_instrument_id": str(first_route["instrument_id"]),
                    "pre_price": identity_price,
                    "post_price": identity_price,
                })
            for route in route_observations:
                if not route.get("pre_contract_uid"):
                    continue
                pair = (adjustment_ratio_overrides or {}).get(product, {}).get((
                    str(route.get("contract_uid") or ""),
                    int(route["effective_at_ns"]), selector,
                ))
                if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                    raise ValueError(
                        f"{product}: no exact Manager-bound ratio input for {selector}"
                    )
                transitions.append({
                    "transition_time_ns": int(route["effective_at_ns"]),
                    "pre_instrument_id": str(route["pre_instrument_id"]),
                    "post_instrument_id": str(route["post_instrument_id"]),
                    "pre_price": str(pair[0]),
                    "post_price": str(pair[1]),
                })
            if not transitions:
                raise ValueError(f"{product}: source receipt has no initial contract route")

            base = BarType.from_str(str(receipt["bar_type"]))
            policy_key = json.dumps(
                manifest, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False,
            )
            digest = hashlib.sha256(
                f"{product}\0{policy_key}".encode("utf-8")
            ).hexdigest()[:10].upper()
            target_symbol = Symbol(f"CF{digest}")
            target_id = InstrumentId(target_symbol, base.instrument_id.venue)
            target_bar_type = BarType.from_str(
                f"{target_id}-{base.spec}-INTERNAL@"
                f"{base.spec.step}-{base.spec.aggregation}-EXTERNAL"
            )
            source_instrument = execution_instrument_by_product.get(str(product))
            if source_instrument is None and isinstance(row[3], FuturesContract):
                source_instrument = row[3]
            if not isinstance(source_instrument, FuturesContract):
                raise ValueError(
                    f"{product}: adjustment target instrument requires a frozen physical futures route"
                )
            target_instrument = FuturesContract(
                instrument_id=target_id,
                raw_symbol=target_symbol,
                asset_class=source_instrument.asset_class,
                underlying=source_instrument.underlying,
                activation_ns=0,
                expiration_ns=(1 << 64) - 1,
                currency=source_instrument.currency,
                price_precision=source_instrument.price_precision,
                price_increment=source_instrument.price_increment,
                multiplier=source_instrument.multiplier,
                lot_size=source_instrument.lot_size,
                min_quantity=source_instrument.min_quantity,
                max_quantity=source_instrument.max_quantity,
                max_price=source_instrument.max_price,
                min_price=source_instrument.min_price,
                margin_init=source_instrument.margin_init,
                margin_maint=source_instrument.margin_maint,
                exchange=source_instrument.exchange,
                tick_scheme=source_instrument.tick_scheme,
                info={"continuous_adjustment_stream": digest},
                ts_event=0,
                ts_init=0,
            )
            adjustment_instruments.append(target_instrument)
            product_bar_types.append(target_bar_type)
            product_params.append({
                "continuous_future_adjustment_mode": mode,
                "continuous_future_transitions": transitions,
            })

        if len(product_bar_types) != stream_count:
            raise ValueError(f"{product}: frozen adjustment stream count changed")
        bar_types.extend(map(str, product_bar_types))
        subscription_params.extend(product_params)

    encoded = json.dumps(subscription_params, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_CONTINUOUS_FUTURE_PARAMS_BYTES:
        raise ValueError("frozen continuous future subscription params exceed the bridge byte budget")
    input_streams = json.dumps({
        "stream_count": stream_count,
        "field_streams": (
            product_field_streams
            if any(reference is not None for reference in column_refs)
            else [0 if stream < 0 else stream + 1 for stream in column_streams]
        ),
    }, ensure_ascii=False, separators=(",", ":"))
    return bar_types, encoded, input_streams, adjustment_instruments


def run_strategy_replay(*, input: ReplayInput, strategy_kind: str, factor_bindings,
                        factor_refs, product, output_dir: Path, max_bars: int = 8,
                        session_calendar=None, batch_minutes: int = 20):
    if strategy_kind != "threshold":
        raise ValueError("single strategy helper requires threshold family")
    result = run_strategy_family_replay(inputs={product:input}, factor_bindings=factor_bindings,
        factor_refs=factor_refs, family=ThresholdState(1,0), output_dir=output_dir,
        max_bars=max_bars, session_calendar=session_calendar, batch_minutes=batch_minutes)
    return {**result,"strategy_kind":strategy_kind,"order_count":result["orders"],
            "catalog":str(input.catalog_dir)}


def _family_rule(family):
    if isinstance(family,CrossSectionalGroup):
        values = asdict(family)
        return {
            "kind": "cross_sectional_group",
            **{
                key: values[key]
                for key in (
                    "split_count", "group_index", "screen_rule", "screen_lower",
                    "screen_upper", "position_policy", "rebalance_trigger",
                    "allocation_policy",
                )
            },
        }
    if isinstance(family,ThresholdState):
        return {"kind":"threshold",**asdict(family)}
    raise ValueError("unsupported native strategy family")


def _family_integer(value: Any, name: str, *, default: int) -> int:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(f"{name} must be an integer") from error
    if not number.is_finite() or number != number.to_integral_value():
        raise ValueError(f"{name} must be an integer")
    return int(number)


def _family_volatility_expression(lookback: int):
    """Build inverse-volatility history with Alpha's public factor DSL."""
    from alpha.factor import ColumnRef
    from tools.data.types import DataColumn

    close = ColumnRef(DataColumn.CLOSE)
    returns = close / close.shift(1) - 1
    return returns.rolling(int(lookback)).semantics(
        min_periods=int(lookback),
    ).std()


def _family_factor_expressions(consumers):
    """Include hidden strategy dependencies in staging and warm-up planning."""
    from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup

    expressions = [
        expression
        for consumer in consumers
        for expression in consumer["factor_bindings"].values()
    ]
    expressions.extend(
        _family_volatility_expression(consumer["family"].volatility_lookback)
        for consumer in consumers
        if isinstance(consumer["family"], CrossSectionalGroup)
        and consumer["family"].allocation_policy == "inverse_volatility"
    )
    return tuple(expressions)


def _build_strategy_family_engine(execution_plan, instruments, *, by_strategy=None):
    from nautilus_trader.model import Venue
    from server.services.nautilus_bridge.engine_factory import build_backtest_engine
    if by_strategy is None:
        if len(execution_plan.strategy_venue_bindings)!=1:
            raise ValueError('multiple strategy routes require explicit per-strategy instruments')
        by_strategy={str(execution_plan.strategy_venue_bindings[0]['strategy_id']):instruments}
    # NETTING exposes one position per instrument; independent target strategies
    # sharing that position cannot use per-strategy position attribution.
    for venue in execution_plan.venues if len(by_strategy)>1 else []:
        if str(venue.get("oms_type","NETTING")).upper()=="NETTING":
            seen=set()
            for rows in by_strategy.values():
                ids={str(x.id) for x in rows if str(x.id.venue).upper()==str(venue["name"]).upper()}
                if seen & ids:raise ValueError("overlapping per-strategy targets require Nautilus HEDGING OMS")
                seen.update(ids)
    engine=build_backtest_engine(execution_plan,by_strategy,trader_id="TR-STRATEGY-001")
    return engine,Venue.from_str(sorted(str(x['name']).upper() for x in execution_plan.venues)[0])


def _validate_route_exclusivity(routes, scopes):
    """Reject simultaneous logical targets that map to one physical position."""
    by_product: dict[str, list[tuple[int, str]]] = {}
    for route in routes:
        available = max(int(route["effective_at_ns"]), int(route["observed_at_ns"]))
        by_product.setdefault(str(route["product_ref"]), []).append((
            available, str(route["execution_instrument_id"]),
        ))
    for strategy_id, scope in scopes.items():
        intervals_by_instrument: dict[str, list[tuple[int, int | None, str]]] = {}
        for product in scope:
            rows = sorted(by_product.get(str(product), ()))
            for index, (start, instrument_id) in enumerate(rows):
                end = rows[index + 1][0] if index + 1 < len(rows) else None
                intervals_by_instrument.setdefault(instrument_id, []).append(
                    (start, end, str(product)),
                )
        for instrument_id, intervals in intervals_by_instrument.items():
            intervals.sort(key=lambda row: (row[0], row[1] or 2**63 - 1))
            previous_end = -1
            previous_product = None
            for start, end, product in intervals:
                if start < previous_end and product != previous_product:
                    raise ValueError(
                        f"strategy {strategy_id} has overlapping signal products routed "
                        f"to the same physical position {instrument_id}: "
                        f"{previous_product} and {product}"
                    )
                if end is None or end > previous_end:
                    previous_end, previous_product = (2**63 - 1 if end is None else end), product


def _catalog_set_inputs(catalogs):
    """Build factor inputs, unique execution catalogs and source-bound routes."""
    from traderesearch_data.nautilus import CatalogSet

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
        inputs[ref.product_ref] = SignalReplayInput(ref.catalog_dir, ref.product_ref)

    execution_inputs = {}
    path_to_contract = {}
    for ref in catalogs.refs:
        folder = Path(ref.catalog_dir).resolve()
        key = str(folder)
        previous = path_to_contract.get(key)
        if previous is not None and previous != ref.contract_uid:
            raise ValueError("one physical catalog directory aliases multiple contract UIDs")
        path_to_contract[key] = ref.contract_uid
        execution_inputs.setdefault(key, ReplayInput(folder, ref.contract_uid))

    receipt_routes: dict[str, Counter[tuple[str, int, int, str]]] = {}
    for ref in catalogs.signal_refs:
        folder = Path(ref.catalog_dir).resolve(strict=True)
        receipt = json.loads(
            (folder / "factor_tester_signal_catalog_receipt.json").read_text()
        )
        if (receipt.get("signal_product_ref") != ref.product_ref
                or receipt.get("series_ref") != ref.series_ref
                or receipt.get("price_basis") != ref.price_basis):
            raise ValueError("signal receipt differs from its typed catalog reference")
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


def _required_term_curve_columns(expressions) -> tuple[str, ...]:
    """Collect Alpha-owned term inputs before source-owned catalog staging."""
    from alpha.factor.term import TermStructureExpr as AlphaTermStructureExpr
    from tools.factors.expr.term_structure import TermStructureOp

    columns = set()
    seen = set()
    pending = list(expressions)
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, TermStructureOp):
            column = node._term_param_values()[3]
            columns.add(str(column))
        elif isinstance(node, AlphaTermStructureExpr):
            columns.add(str(node.column))
        children = getattr(node, "_operands", ())
        if not children:
            children = getattr(node, "operands", ())
        pending.extend(item for item in children if item is not None)
    return tuple(sorted(columns))


def _adjustment_ratio_expressions(node) -> dict[str, Any]:
    """Read frozen Alpha or compatibility ratio operands without walking inputs twice."""
    result = {}
    for role in ("ratio_numerator", "ratio_denominator"):
        expression = getattr(node, role, None)
        if expression is not None:
            result[role] = expression
    if result:
        return result
    roles = tuple(getattr(node, "input_roles", ()))
    operands = tuple(getattr(node, "operands", ()))
    if roles and len(operands) == len(roles) + 1:
        return {
            role: operand
            for role, operand in zip(roles, operands[1:], strict=True)
            if role in {"ratio_numerator", "ratio_denominator"}
        }
    return result


def _walk_factor_nodes(expressions):
    """Walk shared factor roots, including the legacy adjusted-column expansion."""
    pending = list(expressions)
    seen: set[int] = set()
    while pending:
        node = pending.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        yield node
        if (type(node).__module__ == "tools.factors.expr.leaf"
                and type(node).__name__ == "ColumnRef"
                and str(getattr(getattr(node, "column", None), "name", "")).endswith("_ADJUSTED")):
            resolved = node.resolve()
            if resolved is not node:
                pending.append(resolved)
        children = getattr(node, "_operands", ())
        if not children:
            children = getattr(node, "operands", ())
        if not children:
            # Alpha's compact nodes expose some children through named fields
            # (for example RollingOp.data) instead of a legacy `_operands`
            # property. Traverse those FactorExpr edges so source bindings and
            # adjustment operators nested under rolling/shift nodes are frozen.
            children = tuple(
                getattr(node, name)
                for name in (
                    "data", "left", "right", "condition", "when_true",
                    "when_false", "child", "operand",
                )
                if getattr(node, name, None) is not None
            )
        pending.extend(item for item in children if item is not None)


def _required_adjustment_input_plans(
    expressions, *, products: tuple[Any, ...] = (), factor_mode: str | None = None,
) -> tuple[dict[str, Any], ...]:
    """Compile composite ratio inputs into Alpha-owned Rust plan specs."""
    def strip_runtime_keys(value):
        """Keep compatibility evaluator objects out of frozen JSON plans."""
        if isinstance(value, dict):
            return {
                key: strip_runtime_keys(item)
                for key, item in value.items()
                if key != "key_tuples"
            }
        if isinstance(value, list):
            return [strip_runtime_keys(item) for item in value]
        if isinstance(value, tuple):
            return tuple(strip_runtime_keys(item) for item in value)
        return value

    plans: dict[tuple[str, str, str], dict[str, Any]] = {}
    for node in _walk_factor_nodes(expressions):
        operator = getattr(node, "operator", None)
        manifest_method = getattr(operator, "manifest", None)
        if callable(manifest_method):
            manifest = manifest_method()
            if isinstance(manifest, dict):
                ratio_expressions = _adjustment_ratio_expressions(node)
                if ratio_expressions:
                    normalized_operator = dict(manifest)
                    normalized_operator["reuse_source_data"] = False
                    operator_key = json.dumps(
                        normalized_operator, sort_keys=True,
                        separators=(",", ":"), ensure_ascii=False,
                    )
                    for role, expression in ratio_expressions.items():
                        from alpha.factor.core import (
                            ColumnRef as AlphaColumnRef, FactorExpr,
                        )
                        from tools.factors.expr.leaf import ColumnRef as LegacyColumnRef

                        if isinstance(expression, (AlphaColumnRef, LegacyColumnRef)):
                            continue
                        def serialize(*, products_for_plan):
                            if isinstance(expression, FactorExpr):
                                from alpha.factor.spec import to_plan_spec

                                return to_plan_spec(
                                    [expression], products=products_for_plan,
                                    factor_mode=factor_mode,
                                )
                            from tools.factors.alpha_plan import alpha_plan_spec

                            return alpha_plan_spec(
                                expression, products=products_for_plan,
                                factor_mode=factor_mode,
                            )

                        try:
                            ratio_plan = serialize(products_for_plan=products)
                            # Product/category parameters are frozen for the
                            # exact signal series. Compile one-product variants
                            # so a roll evaluator never builds a product-wide
                            # matrix or mistakes another Bundle's equal product
                            # label for this series.
                            product_scoped = bool(
                                ratio_plan is not None
                                and any(node.get("kind") in {"product", "category"}
                                        for node in ratio_plan.get("nodes", ())
                                        if isinstance(node, dict))
                            )
                            plan_products = (
                                tuple(str(value) for value in products)
                                if product_scoped else ("",)
                            )
                            if not plan_products:
                                plan_products = ("",)
                        except (TypeError, ValueError, AttributeError) as error:
                            raise ValueError(
                                f"cannot serialize composite adjustment {role} input: {error}"
                            ) from error
                        for product_ref in plan_products:
                            try:
                                product_plan = (
                                    serialize(products_for_plan=(product_ref,))
                                    if product_scoped else ratio_plan
                                )
                            except (TypeError, ValueError, AttributeError) as error:
                                raise ValueError(
                                    f"cannot serialize composite adjustment {role} input "
                                    f"for {product_ref or 'all products'}: {error}"
                                ) from error
                            if product_plan is None:
                                raise ValueError(
                                    f"composite adjustment {role} input has no Alpha Rust plan"
                                )
                            product_plan = strip_runtime_keys(product_plan)
                            identity = (operator_key, role, product_ref)
                            definition = {
                                "operator": normalized_operator,
                                "role": role,
                                "selector": manifest.get(role),
                                "plan": product_plan,
                            }
                            if product_ref:
                                definition["product_ref"] = product_ref
                            previous = plans.get(identity)
                            if previous is not None and previous != definition:
                                raise ValueError(
                                    "one adjustment ratio selector has conflicting frozen plans"
                                )
                            plans[identity] = definition
    return tuple(plans[key] for key in sorted(plans))


def _required_adjustment_data_columns(
    expressions, *, adjustment_input_plans: tuple[dict[str, Any], ...] = (),
) -> tuple[dict[str, Any], ...]:
    """Freeze exact Bundle columns referenced by direct and composite adjustments."""
    references: dict[str, dict[str, Any]] = {}
    for node in _walk_factor_nodes(expressions):
        operator = getattr(node, "operator", None)
        manifest = getattr(operator, "manifest", None)
        if callable(manifest):
            value = manifest()
            if isinstance(value, dict):
                for name in (
                    "ratio_numerator_source_ref",
                    "ratio_denominator_source_ref",
                ):
                    encoded = value.get(name)
                    if encoded is None:
                        continue
                    try:
                        reference = json.loads(encoded)
                    except (TypeError, ValueError) as error:
                        raise ValueError(
                            f"adjustment {name} is not valid source-reference JSON"
                        ) from error
                    if not isinstance(reference, dict):
                        raise ValueError(f"adjustment {name} must be a source reference object")
                    identity = json.dumps(
                        reference, sort_keys=True, separators=(",", ":"),
                        ensure_ascii=False,
                    )
                    references[identity] = reference
    def collect_plan_columns(plan: object) -> None:
        if not isinstance(plan, dict):
            return
        for reference in plan.get("column_refs", ()):
            if not isinstance(reference, dict):
                continue
            identity = json.dumps(
                reference, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False,
            )
            references[identity] = reference
        for nested in plan.get("adjustment_input_plans", ()):
            if isinstance(nested, dict):
                collect_plan_columns(nested.get("plan"))

    for definition in adjustment_input_plans:
        collect_plan_columns(definition.get("plan"))
    return tuple(references[key] for key in sorted(references))


def _required_adjustment_operators(expressions) -> tuple[dict[str, Any], ...]:
    """Freeze each Alpha-owned adjustment policy once across factor roots."""
    from alpha.factor.adjustment import ContinuousAdjustmentOperator

    operators: dict[str, dict[str, Any]] = {}
    for node in _walk_factor_nodes(expressions):
        value = getattr(node, "operator", None)
        if isinstance(value, ContinuousAdjustmentOperator):
            manifest = value.manifest()
            manifest["reuse_source_data"] = False
            identity = json.dumps(
                manifest, sort_keys=True, separators=(",", ":"),
                ensure_ascii=False,
            )
            operators[identity] = manifest
    return tuple(operators[key] for key in sorted(operators))


def _run_window_date(value: object) -> date:
    from zoneinfo import ZoneInfo

    text = str(value or "").strip()
    if not text:
        raise ValueError("roll adjustment input requires a frozen RunSpec window")
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(ZoneInfo("Asia/Shanghai")).date()


def run_strategy_family_replay(*,inputs,factor_bindings,factor_refs,family,output_dir,
    max_bars=8,max_total_bars=None,execution_plan=None,session_calendar=None,
    batch_minutes=20,trace_path=None,inspect_outputs=False,execution_inputs=None,
    execution_routes=(),factor_mode=None,signal_schedule=None,
    term_curve_events=(),term_curve_catalogs=(),adjustment_ratio_overrides=None,
    adjustment_input_metrics=None,query_memory_limit_bytes=None,
    max_batch_bars=250_000):
    """Single-family compatibility view over the one shared runtime."""
    strategy_id=(str(execution_plan.strategy_venue_bindings[0]['strategy_id'])
                 if execution_plan is not None else 'FactorFamily-000')
    result=run_strategy_families_replay(inputs=inputs,strategies=[dict(strategy_id=strategy_id,
        factor_bindings=factor_bindings,factor_refs=factor_refs,family=family)],output_dir=output_dir,
        max_bars=max_bars,max_total_bars=max_total_bars,execution_plan=execution_plan,session_calendar=session_calendar,
        batch_minutes=batch_minutes,trace_path=trace_path,inspect_outputs=inspect_outputs,
        execution_inputs=execution_inputs,execution_routes=execution_routes,factor_mode=factor_mode,
        signal_schedule=signal_schedule,
        term_curve_events=term_curve_events,term_curve_catalogs=term_curve_catalogs,
        adjustment_ratio_overrides=adjustment_ratio_overrides,
        adjustment_input_metrics=adjustment_input_metrics,
        query_memory_limit_bytes=query_memory_limit_bytes,
        max_batch_bars=max_batch_bars)
    slots=result['strategy_output_slots'][strategy_id]
    return {**result,'factor_roles':sorted(factor_bindings),
        'publications':{role:result['slices'] for role in factor_bindings},
        'factor_refs':dict(factor_refs),'factor_output_slots':slots}


def run_strategy_families_replay(*,inputs,strategies,output_dir,max_bars=8,execution_plan=None,
    max_total_bars=None,session_calendar=None,batch_minutes=20,trace_path=None,
    inspect_outputs=False,execution_inputs=None,execution_routes=(),factor_mode=None,
    signal_schedule=None,
    term_curve_events=(),term_curve_catalogs=(),adjustment_ratio_overrides=None,
    adjustment_input_metrics=None,query_memory_limit_bytes=None,
    max_batch_bars=250_000):
    """One Catalog replay and CSE Actor for every compatible native consumer."""
    from nautilus_trader import _libnautilus as native
    attach_factor_family = native.attach_factor_family
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig, DataEngineConfig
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
        if set(bindings)!=set(refs) or 'signal' not in refs:raise ValueError('factor roles must exactly bind frozen refs and include signal')
        allowed_roles = {"signal", "ranking", "screen", "sizing"} if isinstance(
            strategy['family'], CrossSectionalGroup,
        ) else {"signal"}
        unknown_roles = set(bindings) - allowed_roles
        if unknown_roles:
            raise ValueError(
                "strategy family has unconsumed factor roles: "
                + ", ".join(sorted(unknown_roles))
            )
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
            volatility = _family_volatility_expression(lookback)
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
            rule=_family_rule(strategy['family']),
            product_indices=product_indices,
        )
        if isinstance(strategy['family'], CrossSectionalGroup):
            consumer["sizing_transform"] = strategy['family'].sizing_transform
            consumer["volatility_lookback"] = strategy['family'].volatility_lookback
            consumer["volatility_warmup"] = strategy['family'].volatility_warmup
        consumers.append(consumer)
    opened={product:_load_input(item) for product,item in inputs.items()}
    physical_inputs = inputs if execution_inputs is None else execution_inputs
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
        physical_inputs = {
            key: value for key, value in execution_inputs.items()
            if str(key) in used_catalog_keys
        }
    execution_opened = {
        key: _load_input(item) for key, item in physical_inputs.items()
    }
    replay_rows = tuple(opened.values()) + tuple(
        row for key, row in execution_opened.items()
        if all(row[0] != signal_row[0] for signal_row in opened.values())
    )
    # The frozen limit covers every opened signal and physical source, not
    # each product independently. Fail before assembling native instruments.
    input_cap=max_bars*len(replay_rows) if max_total_bars is None else max_total_bars
    preflight_catalogs(replay_rows,max_input_bars=input_cap)
    precompute_max_rows=sum(int(row[2]["selected_count"]) for row in opened.values())
    engine_opened = {}
    for row in (*opened.values(), *execution_opened.values()):
        folder, _catalog, receipt, instrument = row
        existing = engine_opened.get(str(instrument.id))
        if existing is not None and existing[0] != folder:
            raise ValueError(
                f"multiple frozen catalog sources provide execution instrument {instrument.id}"
            )
        engine_opened[str(instrument.id)] = row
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
        _validate_route_exclusivity(
            [
                {
                    **route,
                    "product_ref": str(products[int(route["signal_index"])]),
                }
                for route in native_routes
            ],
            scopes,
        )
    spec,slots=_compile_frozen_roots(
        roots, products, session_calendar,
        source_freq=_source_frequency(opened),
        factor_mode=factor_mode,
    )
    if signal_schedule is not None:
        scheduled_refs = [
            ref
            for output_refs in consumer_output_refs.values()
            for role, ref in output_refs.items()
            if role in {"signal", "ranking", "screen", "sizing"}
        ]
        spec, slots = _append_signal_schedule_outputs(
            spec, slots, scheduled_refs, signal_schedule, session_calendar,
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
        from .term_curve_data import register_term_curve_snapshot_type, write_term_curve_catalog

        register_term_curve_snapshot_type()
        term_curve_tmp = tempfile.TemporaryDirectory(prefix="tr-term-curve-")
        additional_catalogs = (write_term_curve_catalog(term_curve_events, term_curve_tmp.name),)
    elif term_curve_catalogs:
        required_columns = set(map(str, spec["term_columns"]))
        covered_products = set()
        for item in term_curve_catalogs:
            if item.get("type_name") != "FactorTermCurveSnapshot":
                raise ValueError("term curve catalog has an unsupported Nautilus custom type")
            columns = set(map(str, item.get("columns", ())))
            if not required_columns <= columns:
                raise ValueError("source term curve catalog omits a frozen factor column")
            covered_products.update(map(str, item.get("product_refs", ())))
        if not set(map(str, products)) <= covered_products:
            raise ValueError("source term curve catalogs do not cover every frozen signal product")
        additional_catalogs = term_curve_catalogs
    if additional_catalogs:
        from .term_curve_data import register_term_curve_snapshot_type

        register_term_curve_snapshot_type()
    from alpha.factor.spec import scope_plan_outputs
    requests=[];requested_roles=[]
    for consumer,strategy in zip(consumers,strategies,strict=True):
        identity = str(strategy['strategy_id'])
        for role,ref in consumer_output_refs[identity].items():
            requests.append((slots[ref],consumer['product_indices']))
            requested_roles.append((identity,role))
    spec,scoped_slots=scope_plan_outputs(spec,requests,len(products))
    from .warmup import bind_observed_source_clock, require_observed_clock_runtime
    spec = bind_observed_source_clock(spec, {str(p): row[2] for p, row in opened.items()})
    require_observed_clock_runtime(spec, native)
    strategy_slots={identity:{} for identity in consumer_output_refs}
    for (identity,role),slot in zip(requested_roles,scoped_slots,strict=True):strategy_slots[identity][role]=slot
    for consumer,strategy in zip(consumers,strategies,strict=True):
        identity = str(strategy['strategy_id'])
        consumer['signal_output']=strategy_slots[identity]['signal']
        if isinstance(strategy['family'], CrossSectionalGroup):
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
        from .warmup import freeze_warmup_settings,resolve_run_warmup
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
    signal_bar_types, bar_subscription_params_json, bar_input_streams_json, adjustment_instruments = _native_signal_bar_inputs(
        opened, spec, execution_opened, execution_routes,
        adjustment_ratio_overrides=adjustment_ratio_overrides,
    )
    def build_engine():
        if execution_plan is not None:
            result, result_venue = _build_strategy_family_engine(
                execution_plan, instruments, by_strategy=by_strategy,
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
        result=BacktestEngine(config=BacktestEngineConfig(
            trader_id=TraderId.from_str('TR-STRATEGY-001'),
            # Historical replay is event-driven: a roll-adjusted stream must
            # not invent bars during gaps in its source catalog.
            data_engine=DataEngineConfig(time_bars_build_with_no_updates=False),
        ))
        result_venue=Venue('CFFEX')
        result.add_venue(venue=result_venue,oms_type=OmsType.HEDGING if len(strategies)>1 else OmsType.NETTING,
            account_type=AccountType.MARGIN,base_currency=Currency.from_str('CNY'),
            starting_balances=[Money.from_str('1000000 CNY')],
            fee_model=MakerTakerFeeModel(maker_rate=Decimal(0),taker_rate=Decimal(0)))
        for instrument in instruments:result.add_instrument(instrument)
        for instrument in adjustment_instruments:result.add_instrument(instrument)
        return result, result_venue

    precomputed_series=None
    precomputed_factor_rows=0
    precomputed_factor_bytes=0
    factor_precompute_passes=0
    precompute_replay=None
    if factor_mode == "precomputed":
        pre_engine, _pre_venue = build_engine()
        try:
            # Nautilus needs the physical contract bars to synthesize a
            # continuous Bar when an Alpha adjustment operator is active.
            # With raw columns or an exact Bundle-precomputed column, the
            # factor-only pass needs signal catalogs alone; execution catalogs
            # are consumed by the later trading replay.
            precompute_rows = (
                replay_rows if spec.get("adjustment_operators")
                else tuple(opened.values())
            )
            precompute_bar_cap = (
                input_cap if spec.get("adjustment_operators")
                else precompute_max_rows
            )
            precompute_memory_limit_bytes = (
                _catalog_query_memory_budget(len(precompute_rows))
                if query_memory_limit_bytes is None
                else query_memory_limit_bytes
            )
            pre_runtime=native.attach_factor_precompute(
                engine=pre_engine,
                plan_json=json.dumps(spec),
                products=list(map(str,products)),
                bar_types=signal_bar_types,
                calendar_json=json.dumps([(x.start_ns,x.end_ns) for x in session_calendar.sessions] if session_calendar else []),
                max_rows=precompute_max_rows,
                max_bytes=MAX_PRECOMPUTED_FACTOR_BYTES,
                bar_subscription_params_json=bar_subscription_params_json,
                bar_input_streams_json=bar_input_streams_json,
            )
            try:
                precompute_replay=replay_catalog_batches(
                    pre_engine,
                    precompute_rows,
                    max_input_bars=precompute_bar_cap,
                    batch_minutes=batch_minutes,
                    query_memory_limit_bytes=precompute_memory_limit_bytes,
                    max_batch_bars=max_batch_bars,
                    additional_catalogs=additional_catalogs,
                )
            except Exception:
                pre_runtime.ensure_success()
                raise
            pre_runtime.ensure_success()
            precomputed_series=pre_runtime.take_precomputed_series()
            precomputed_factor_rows=precomputed_series.rows
            precomputed_factor_bytes=precomputed_series.bytes
            factor_precompute_passes=1
        finally:
            pre_engine.dispose()

    engine,venue=build_engine()
    try:
        runtime=attach_factor_family(engine=engine,plan_json=json.dumps(spec),products=list(map(str,products)),
            bar_types=signal_bar_types,consumers_json=json.dumps(consumers),
            calendar_json=json.dumps([(x.start_ns,x.end_ns) for x in session_calendar.sessions] if session_calendar else []),
            trace_path=None if trace_path is None else str(trace_path),
            execution_routes_json=json.dumps(native_routes),precomputed=precomputed_series,
            bar_subscription_params_json=bar_subscription_params_json,
            bar_input_streams_json=bar_input_streams_json)
        try:
            trading_memory_limit_bytes = (
                _catalog_query_memory_budget(len(replay_rows))
                if query_memory_limit_bytes is None
                else query_memory_limit_bytes
            )
            replay=replay_catalog_batches(engine,replay_rows,max_input_bars=input_cap,
                batch_minutes=batch_minutes,
                query_memory_limit_bytes=trading_memory_limit_bytes,
                max_batch_bars=max_batch_bars,
                additional_catalogs=(
                    () if factor_mode == "precomputed" else additional_catalogs
                ))
        except Exception:
            runtime.raise_if_failed();raise
        runtime.ensure_success()
        reports=export_backtest_reports(engine,Path(output_dir),venue=venue,performance_window=warmup)
        public_strategy_slots = {
            identity: {
                role: slot for role, slot in outputs.items()
                if not role.startswith("_")
            }
            for identity, outputs in strategy_slots.items()
        }
        latest={identity:{role:runtime.latest_output(slot) for role,slot in outputs.items()} for identity,outputs in public_strategy_slots.items()} if inspect_outputs else {}
        return dict(warmup=warmup,latest_outputs=latest,engine='nautilus_trader',products=sorted(map(str,products)),**replay,slices=runtime.slice_count,
            factor_plan_nodes=runtime.node_count,factor_actors=1,strategy_publications=runtime.consumer_counts,
            python_factor_bar_callbacks=0,rank_passes=runtime.rank_passes,
            factor_mode=factor_mode,factor_precompute_passes=factor_precompute_passes,
            trading_replay_passes=1,precomputed_factor_rows=precomputed_factor_rows,
            precomputed_factor_bytes=precomputed_factor_bytes,
            precomputed_factor_byte_budget=(
                MAX_PRECOMPUTED_FACTOR_BYTES if factor_mode == "precomputed" else 0
            ),
            factor_precompute_replay=precompute_replay,
            strategy_output_slots=public_strategy_slots,
            strategy_factor_refs=role_refs,strategy_runtime_ids=dict(runtime.consumer_strategy_ids),
            execution_route_count=len(native_routes),execution_route_provenance=tuple(route_provenance),
            adjustment_input_metrics=dict(adjustment_input_metrics or {}),
            orders=engine.get_result().total_orders,reports=reports)
    finally:
        engine.dispose()


def run_strategy_family_run_spec(
    *, job_spec: dict[str, Any], plan: dict[str, Any], output_dir: Path,
    adjustment_reader=None,
) -> dict[str, Any]:
    """Resolve frozen factor roles and product catalogs from one Job RunSpec."""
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
    from server.services.nautilus_bridge.config import compile_frozen_execution_plan
    execution_plan = compile_frozen_execution_plan(
        settings, feed_kind='bar',
        adapter_capabilities=frozenset({
            'native_bar_open_market_orders',
            'native_bar_volume_consumption',
            'daily_settlement',
        }),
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
                _family_integer(parameters.get('split_count'), 'split_count', default=0),
                _family_integer(parameters.get('group_index'), 'group_index', default=0),
                str(parameters.get('screen_rule') or 'disabled'),
                float(parameters.get('screen_lower') or 0),
                float(parameters.get('screen_upper') or 0),
                str(parameters.get('position_policy') or 'rebalance_to_target'),
                str(parameters.get('rebalance_trigger') or 'on_factor_signal'),
                allocation_policy,
                str(parameters.get('sizing_transform') or 'proportional'),
                _family_integer(
                    parameters.get('volatility_lookback'),
                    'volatility_lookback',
                    default=20,
                ),
                str(parameters.get('volatility_warmup') or 'equal_notional'),
            )
        elif kind=='threshold':
            family=ThresholdState(float(parameters.get('entry_threshold') or 0),float(parameters.get('exit_threshold') or 0),str(parameters.get('side_mode') or 'long_short'))
        else:raise ValueError(f'unsupported strategy family: {kind}')
        roles=template.get('factor_roles')
        if not isinstance(roles,dict) or not roles:raise ValueError('strategy has no factor role bindings')
        allowed_roles = {"signal", "ranking", "screen", "sizing"} if kind == "cross_sectional_group" else {"signal"}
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
        if 'signal' not in bindings and len(bindings)==1:
            role=next(iter(bindings));bindings={'signal':bindings[role]};factor_refs={'signal':factor_refs[role]}
        consumers.append(dict(strategy_id=str(template.get('strategy_id') or f'FactorFamily-{i:03}'),
            family=family,factor_bindings=bindings,factor_refs=factor_refs,products=template.get('products') or None))
    term_columns = _required_term_curve_columns(
        expression
        for consumer in consumers
        for expression in consumer["factor_bindings"].values()
    )
    catalogs = plan.get("catalog_inputs")
    source_adapter = plan.get("source_adapter") or {}
    window = plan.get("run_window") or {}
    staging_requests = plan.get("catalog_staging")
    if not isinstance(catalogs, dict) or not catalogs:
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
    factor_expressions = _family_factor_expressions(consumers)
    adjustment_input_plans = _required_adjustment_input_plans(
        factor_expressions, products=signal_products,
        factor_mode=execution_plan.factor_mode,
    )
    adjustment_data_columns = _required_adjustment_data_columns(
        factor_expressions, adjustment_input_plans=adjustment_input_plans,
    )
    adjustment_operators = _required_adjustment_operators(factor_expressions)
    if not isinstance(catalogs, dict) or not catalogs:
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
        catalogs = stage_run_spec_catalogs(
            staging_requests=staging_requests,
            source_key=str(source_adapter.get("member_key") or ""),
            frequency=str(source_adapter.get("frequency") or ""),
            start_utc=data_start,
            end_utc=str(window.get("end") or ""),
            target_root=Path(output_dir) / "catalogs",
            max_input_bars=plan.get('max_input_bars'),
            execution_binding=plan.get("execution_binding"),
            term_columns=term_columns,
            performance_start_utc=performance_start,
            history_requirement=history_requirement,
        )
        plan = {**plan, "catalog_inputs": catalogs}
    from traderesearch_data.nautilus import CatalogSet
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
                term_curve_catalogs=term_curve_catalogs)
    adjustment_ratio_overrides = {}
    adjustment_input_metrics = {
        "source_rows": 0, "source_bytes": 0,
        "source_reader_calls": 0, "rust_plan_evaluations": 0,
    }
    if adjustment_operators and signal_refs:
        from .adjustment_inputs import build_adjustment_ratio_overrides

        binding = plan.get("execution_binding") or {}
        if not isinstance(binding, dict):
            raise ValueError("strategy Job has no frozen adjustment source binding")
        adjustment_ratio_overrides, adjustment_input_metrics = build_adjustment_ratio_overrides(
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
    if len(consumers)==1 and 'strategy_families' not in plan:
        consumer=consumers[0]
        return run_strategy_family_replay(**common,factor_bindings=consumer['factor_bindings'],
            factor_refs=consumer['factor_refs'],family=consumer['family'])
    return run_strategy_families_replay(**common,strategies=consumers)
