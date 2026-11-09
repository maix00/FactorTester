"""Bind frozen factor columns to source-owned Nautilus Bar streams."""
from __future__ import annotations

import hashlib
import json
from typing import Any

MAX_CONTINUOUS_FUTURE_PARAMS_BYTES = 8 * 1024 * 1024

def _native_signal_bar_inputs(
    opened, plan, execution_opened, execution_routes, *,
    adjustment_ratio_overrides: dict[str, dict] | None = None,
):
    """Bind each frozen input column to its own receipt-bound Bar stream."""
    from nautilus_trader.model import (
        BarType, FuturesContract, InstrumentId, Symbol, Venue,
    )
    from alpha.factor.operators.adjustment import ContinuousAdjustmentOperator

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
    from alpha.factor import bundle_adjustment_policy_matches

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
                    if not bundle_adjustment_policy_matches(reuse_policy, reference):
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
