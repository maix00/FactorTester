"""Bounded roll-input gathering; all composite factor math runs in Alpha Rust."""
from __future__ import annotations

import json
import time
from bisect import bisect_right
from datetime import date, datetime, timedelta
from datetime import time as datetime_time
from decimal import Decimal
from zoneinfo import ZoneInfo

_MAX_TOTAL_ROWS = 100_000
_MAX_REFS = 128
_MAX_TOTAL_BYTES = 32 * 1024 * 1024
_MAX_PANEL_BYTES = 4 * 1024 * 1024


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _canonical_product_ref(value: object) -> str:
    return str(value or "").removeprefix("product:")


def _matches_signal_product(reference: dict, signal_ref) -> bool:
    series_ref = _canonical_product_ref(reference.get("series_ref"))
    if series_ref:
        # A typed continuous-series reference is an exact identity. Stripping
        # its ``::variant`` suffix merges distinct factor-axis products.
        return series_ref == _canonical_product_ref(
            getattr(signal_ref, "series_ref", ""),
        )
    product_ref = _canonical_product_ref(reference.get("product_ref"))
    identities = {
        _canonical_product_ref(getattr(signal_ref, name, ""))
        for name in ("product_ref", "series_ref", "source_product_ref")
    }
    return bool(product_ref and product_ref in identities)


def _input_key(reference: dict) -> str:
    return _canonical(reference)


def _panel_cache_key(reference, binding, contract_uids, start, end) -> str:
    return _canonical({
        "column_ref": reference,
        "source_ref": binding.get("source_ref"),
        "contract_uids": contract_uids,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
    })


def _previous_value(
    panel: dict, contract_uid: str, asof: date, *, exact_day: bool,
) -> tuple[str, date]:
    values = panel["by_contract"].get(contract_uid) or {}
    if exact_day:
        if asof not in values:
            raise ValueError(f"{contract_uid}/{asof}: adjustment source is missing the frozen trading day")
        return values[asof], asof
    days = panel["days_by_contract"].get(contract_uid) or ()
    index = bisect_right(days, asof) - 1
    if index < 0:
        raise ValueError(
            f"{contract_uid}/{asof}: adjustment source has no prior trading-day value"
        )
    return values[days[index]], days[index]


def _roll_asof_day(route: dict) -> date:
    event_day = datetime.fromtimestamp(
        int(route["effective_at_ns"]) // 1_000_000_000, ZoneInfo("Asia/Shanghai"),
    ).date()
    # Older staged receipts only carried the event clock. A new receipt binds
    # the trading-day label of the first Bar, including night sessions.
    trading_day = date.fromisoformat(route["trading_day"]) if "trading_day" in route else event_day
    return min(event_day, trading_day - timedelta(days=1))


def _roll_input_days(receipt: dict) -> list[tuple[dict, date, bool]]:
    """Anchor each roll to a completed observed session when the receipt has one."""
    close_by_day = {
        date.fromisoformat(item["trading_day"]): int(item["end_ns"])
        for item in receipt.get("session_summaries") or ()
    }
    observed_days = sorted(close_by_day)
    transitions = []
    for route in receipt.get("route_observations") or ():
        if not route.get("pre_contract_uid"):
            continue
        cutoff = _roll_asof_day(route)
        index = bisect_right(observed_days, cutoff) - 1
        if index < 0:
            transitions.append((route, cutoff, False))
            continue
        trading_day = observed_days[index]
        if close_by_day[trading_day] > int(route["effective_at_ns"]):
            raise ValueError("roll adjustment trading day has not closed at the transition")
        transitions.append((route, trading_day, True))
    return transitions


def _history_rows(plan: dict) -> int:
    if (not isinstance(plan, dict) or not isinstance(plan.get("nodes"), list)
            or not isinstance(plan.get("outputs"), list)
            or len(plan["outputs"]) != 1):
        raise ValueError("adjustment ratio plan has an invalid node/output shape")
    output = plan["outputs"][0]
    if type(output) is not int or not 0 <= output < len(plan["nodes"]):
        raise ValueError("adjustment ratio plan references an unknown output node")
    from alpha.factor.warmup import warmup_requirements

    combined = warmup_requirements(plan).get("combined")
    if not isinstance(combined, dict):
        raise TypeError("Alpha did not return adjustment input history requirements")
    blockers = tuple(combined.get("blockers") or ())
    if blockers:
        raise ValueError(
            "adjustment ratio plan history is unresolved in Alpha: "
            + ", ".join(str(value) for value in blockers)
        )

    # Adjustment panels are keyed by trading day. Convert Alpha's native
    # history units to a conservative daily-row bound; the caller expands it
    # to calendar days before making the bounded Manager read.
    source_bars = int(combined.get("source_bars") or 0)
    trading_days = int(combined.get("trading_days") or 0)
    full_partitions = int(combined.get("full_partitions") or 0)
    elapsed_ns = int(combined.get("elapsed_ns") or 0)
    elapsed_days = (elapsed_ns + 86_400_000_000_000 - 1) // 86_400_000_000_000
    required = 1 + source_bars + trading_days + full_partitions + elapsed_days
    if required > _MAX_TOTAL_ROWS:
        raise ValueError("adjustment ratio plan history exceeds the 100000 row limit")
    return max(1, required)


def _load_panel(reader, binding, *, contract_uids, start, end, remaining_rows):
    reference = binding["column_ref"]
    source_ref = binding.get("source_ref")
    node_id = ((binding.get("offer") or {}).get("installation") or {}).get("node_id")
    if not source_ref or not node_id:
        raise ValueError("adjustment input binding is missing its frozen source or node")
    response = reader(
        column_ref=reference,
        contract_uids=contract_uids,
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        max_rows=remaining_rows,
    )
    if not isinstance(response, dict):
        raise TypeError("adjustment input reader returned a malformed panel")
    if response.get("source_ref") != source_ref or response.get("node_id") != node_id:
        raise ValueError("adjustment input panel does not match the frozen source and node")
    response_bytes = len(_canonical(response).encode("utf-8"))
    if (response_bytes > _MAX_PANEL_BYTES
            or _canonical(response.get("column_ref")) != _canonical(reference)
            or not isinstance(response.get("rows"), list)
            or len(response["rows"]) > remaining_rows
            or not isinstance(response.get("contract_intervals"), list)):
        raise ValueError("adjustment input reader returned an invalid or excessive panel")
    expected = set(contract_uids)
    by_contract: dict[str, dict[date, str]] = {}
    for item in response["rows"]:
        if not isinstance(item, dict) or set(item) != {"contract_uid", "trading_day", "value"}:
            raise ValueError("adjustment input row is malformed")
        uid = item["contract_uid"]
        day = date.fromisoformat(item["trading_day"])
        value = Decimal(str(item["value"]))
        if (uid not in expected or not value.is_finite() or not start <= day <= end
                or day in by_contract.setdefault(uid, {})):
            raise ValueError("adjustment input row identity or numeric value is invalid")
        by_contract[uid][day] = str(value)
    intervals = response["contract_intervals"]
    interval_uids = [
        item.get("contract_uid")
        for item in intervals
        if isinstance(item, dict)
    ]
    if (len(interval_uids) != len(intervals)
            or len(interval_uids) != len(expected)
            or set(interval_uids) != expected):
        raise ValueError(
            "adjustment input calendar has duplicate or unrequested contracts"
        )
    days_by_contract = {
        uid: tuple(sorted(values)) for uid, values in by_contract.items()
    }
    return {
        "by_contract": by_contract,
        "days_by_contract": days_by_contract,
        "row_count": len(response["rows"]),
        "byte_count": response_bytes,
    }


def _evaluate_plan(
    definition, contract_uid, asof, panels, native_refs, signal_ref, *, history_rows, exact_day,
):
    import numpy as np
    from alpha.factor.operators.adjustment import evaluate_adjustment_factor_plan

    plan = definition.get("plan")
    if not isinstance(plan, dict):
        raise TypeError("composite ratio input is missing its Alpha Rust plan")
    columns = list(plan.get("columns") or ())
    references = list(plan.get("column_refs") or (None,) * len(columns))
    if len(references) != len(columns):
        raise ValueError("ratio input plan column identities are malformed")
    keys = []
    for name, reference in zip(columns, references, strict=True):
        if reference is not None:
            keys.append(_input_key(reference))
            continue
        matches = [item for item in native_refs
                   if _matches_signal_product(item, signal_ref)
                   and item.get("column") == str(name).upper()]
        if len(matches) != 1:
            raise ValueError(
                f"native ratio column {name!r} has no unique source-bound history ref"
            )
        keys.append(_input_key(matches[0]))
    available_days = set()
    for key in keys:
        panel = panels.get(key)
        if panel is None:
            raise ValueError("ratio input plan references an unstaged source column")
        available_days.update(
            day for day in panel["by_contract"].get(contract_uid, {}) if day <= asof
        )
    if not available_days:
        raise ValueError(f"{contract_uid}/{asof}: ratio input plan has no source history")
    if exact_day and asof not in available_days:
        raise ValueError(f"{contract_uid}/{asof}: adjustment source is missing the frozen trading day")
    ordered_days = sorted(available_days)
    selected_days = ordered_days[-history_rows:]
    timestamps = np.asarray([
        int(datetime.combine(day, datetime_time(15, 0), ZoneInfo("Asia/Shanghai")).timestamp() * 1e9)
        for day in selected_days
    ], dtype=np.int64)
    matrix = np.full((len(selected_days), len(keys)), np.nan, dtype=np.float64)
    for column_index, key in enumerate(keys):
        values = panels[key]["by_contract"].get(contract_uid, {})
        for row_index, day in enumerate(selected_days):
            raw = values.get(day)
            if raw is not None:
                matrix[row_index, column_index] = float(raw)
    boundary_names = list(plan.get("boundaries") or ())
    boundaries = np.zeros((len(selected_days), len(boundary_names)), dtype=np.uint8)
    for index, name in enumerate(boundary_names):
        if name in {"trading_day_start", "session_start"}:
            boundaries[:, index] = 1
    result = evaluate_adjustment_factor_plan(
        plan, timestamps, matrix, boundaries=boundaries,
    )
    value = Decimal(str(result))
    if not value.is_finite():
        raise ValueError("Alpha Rust adjustment plan returned a non-finite value")
    return str(value), selected_days[-1]


def _native_selector_column(role: str, operator: dict) -> str | None:
    prefix = {
        "ratio_numerator": "previous_active_contract_end_",
        "ratio_denominator": "new_contract_previous_trading_day_",
    }.get(role)
    selector = str(operator.get(role) or "")
    if prefix is None or not selector.startswith(prefix):
        return None
    suffix = selector[len(prefix):].upper()
    if suffix.startswith("BUNDLE:"):
        return None
    if suffix.startswith(("FACTOR-PARAM:", "FACTOR_PARAM_")):
        return None
    return suffix


def build_adjustment_ratio_overrides(
    *, signal_refs, operators, plans, data_columns, bound_inputs,
    reader,
) -> tuple[dict, dict]:
    """Read exact typed columns once and return per-roll transition overrides.

    ``reader`` is the Manager-backed bulk source API. It is called once per
    distinct bound column and signal product, never once per Bar. The plan
    panels are evaluated in Alpha's Rust kernel at each distinct contract/day.
    """
    started = time.perf_counter()
    if not operators:
        return {}, {
            "source_rows": 0, "source_bytes": 0,
            "source_reader_calls": 0, "rust_plan_evaluations": 0,
            "input_gather_seconds": 0.0,
        }
    if not callable(reader):
        raise TypeError("factor adjustment inputs require the authenticated Manager reader")

    direct_refs = {}
    normalized_operators = []
    for raw in operators:
        operator = dict(raw)
        operator["reuse_source_data"] = False
        normalized_operators.append(operator)
        for role in ("ratio_numerator", "ratio_denominator"):
            encoded = operator.get(f"{role}_source_ref")
            if encoded:
                reference = json.loads(encoded) if isinstance(encoded, str) else encoded
                direct_refs[_input_key(reference)] = reference
    for definition in plans:
        plan = definition.get("plan") if isinstance(definition, dict) else None
        if not isinstance(plan, dict):
            continue
        for reference in plan.get("column_refs", ()):
            if isinstance(reference, dict):
                direct_refs[_input_key(reference)] = reference
    declared_data_columns = {
        _input_key(reference) for reference in data_columns
        if isinstance(reference, dict)
    }
    if not set(direct_refs) <= declared_data_columns:
        raise ValueError("adjustment plan references a column outside the frozen input declaration")
    if len(direct_refs) > _MAX_REFS:
        raise ValueError("adjustment ratio input references exceed the 128-column limit")

    binding_by_ref = {}
    for item in bound_inputs:
        if not isinstance(item, dict) or not isinstance(item.get("column_ref"), dict):
            continue
        key = _input_key(item["column_ref"])
        if key in binding_by_ref:
            raise ValueError(
                "adjustment input source ref has duplicate frozen bindings"
            )
        binding_by_ref[key] = item
    transitions_by_product: dict[str, list[tuple[dict, date, bool]]] = {}
    history_rows_by_plan: dict[int, int] = {}
    panels_by_product: dict[str, dict[str, dict]] = {}
    native_by_product: dict[str, list[dict]] = {}
    staged_panel_cache: dict[str, dict] = {}
    all_rows = 0
    total_bytes = 0
    reader_calls = 0
    for signal_ref in signal_refs:
        matching_direct = {
            key: reference for key, reference in direct_refs.items()
            if _matches_signal_product(reference, signal_ref)
        }
        matching_native = [
            item.get("column_ref") for item in bound_inputs
            if isinstance(item.get("column_ref"), dict)
            and item["column_ref"].get("kind") == "native_column"
            and _matches_signal_product(item["column_ref"], signal_ref)
        ]
        if len(matching_direct) + len(matching_native) > _MAX_REFS:
            raise ValueError("adjustment ratio inputs exceed the 128-column limit")
        receipt = json.loads(
            (signal_ref.catalog_dir / "factor_tester_signal_catalog_receipt.json")
            .read_text(encoding="utf-8"),
        )
        transitions = _roll_input_days(receipt)
        if not transitions:
            continue
        transitions_by_product[signal_ref.product_ref] = transitions
        route_uids = sorted({
            str(uid)
            for row, _asof, _exact in transitions
            for uid in (row.get("pre_contract_uid"), row.get("contract_uid"))
            if uid
        })
        product_plans = [
            definition for definition in plans
            if not definition.get("product_ref")
            or _matches_signal_product(
                {"product_ref": definition.get("product_ref")}, signal_ref,
            )
        ]
        history_rows = 1
        for definition in product_plans:
            plan = definition.get("plan")
            if isinstance(plan, dict):
                if id(plan) not in history_rows_by_plan:
                    history_rows_by_plan[id(plan)] = _history_rows(plan)
                history_rows = max(history_rows, history_rows_by_plan[id(plan)])
        history_days = max(45, history_rows * 5 + 30)
        asof_days = [asof for _row, asof, _exact in transitions]
        source_start = min(asof_days) - timedelta(days=history_days)
        source_end = max(asof_days)
        panels = {}
        for key, reference in matching_direct.items():
            bound = binding_by_ref.get(key)
            if bound is None:
                raise ValueError("adjustment ratio source ref is not frozen in the Job binding")
            cache_key = _panel_cache_key(
                reference, bound, route_uids, source_start, source_end,
            )
            cached_panel = staged_panel_cache.get(cache_key)
            if cached_panel is not None:
                panels[key] = cached_panel
                continue
            remaining = _MAX_TOTAL_ROWS - all_rows
            if remaining <= 0:
                raise ValueError("total roll adjustment input rows exceed 100000")
            panel = _load_panel(
                reader, bound, contract_uids=route_uids,
                start=source_start, end=source_end, remaining_rows=remaining,
            )
            panels[key] = panel
            staged_panel_cache[cache_key] = panel
            all_rows += panel["row_count"]
            total_bytes += panel["byte_count"]
            reader_calls += 1
            if total_bytes > _MAX_TOTAL_BYTES:
                raise ValueError("total roll adjustment input exceeds the 32 MiB byte budget")
        for native in matching_native:
            key = _input_key(native)
            bound = binding_by_ref.get(key)
            if bound is None:
                raise ValueError("native adjustment source is not frozen in the Job binding")
            cache_key = _panel_cache_key(
                native, bound, route_uids, source_start, source_end,
            )
            cached_panel = staged_panel_cache.get(cache_key)
            if cached_panel is not None:
                panels[key] = cached_panel
                continue
            remaining = _MAX_TOTAL_ROWS - all_rows
            if remaining <= 0:
                raise ValueError("total roll adjustment input rows exceed 100000")
            panel = _load_panel(
                reader, bound, contract_uids=route_uids,
                start=source_start, end=source_end, remaining_rows=remaining,
            )
            panels[key] = panel
            staged_panel_cache[cache_key] = panel
            all_rows += panel["row_count"]
            total_bytes += panel["byte_count"]
            reader_calls += 1
            if total_bytes > _MAX_TOTAL_BYTES:
                raise ValueError("total roll adjustment input exceeds the 32 MiB byte budget")
        panels_by_product[signal_ref.product_ref] = panels
        native_by_product[signal_ref.product_ref] = matching_native

    overrides = {}
    evaluation_cache = {}
    rust_evaluations = 0
    for signal_ref in signal_refs:
        panels = panels_by_product.get(signal_ref.product_ref, {})
        native_refs = native_by_product.get(signal_ref.product_ref, [])
        if not panels and any(
            _matches_signal_product(reference, signal_ref)
            for reference in direct_refs.values()
        ):
            raise ValueError("roll adjustment source history was not staged")
        for route, asof_day, exact_day in transitions_by_product.get(signal_ref.product_ref, ()):
            old_uid = str(route["pre_contract_uid"])
            new_uid = str(route["contract_uid"])
            route_prices = route.get("adjustment_inputs") or {}
            for operator in normalized_operators:
                selector = f"{operator.get('ratio_numerator')}|{operator.get('ratio_denominator')}"
                existing = route_prices.get(selector)
                pair = list(existing) if isinstance(existing, (list, tuple)) else [None, None]
                evaluation_days = [None, None]
                for side, role, uid in (
                    (0, "ratio_numerator", old_uid),
                    (1, "ratio_denominator", new_uid),
                ):
                    encoded = operator.get(f"{role}_source_ref")
                    if encoded:
                        reference = json.loads(encoded) if isinstance(encoded, str) else encoded
                        key = _input_key(reference)
                        panel = panels.get(key)
                        if panel is None:
                            raise ValueError("direct adjustment source column has no history panel")
                        pair[side], evaluation_days[side] = _previous_value(
                            panel, uid, asof_day, exact_day=exact_day,
                        )
                        continue
                    definition = next((
                        item for item in plans
                        if item.get("role") == role
                        and _canonical(item.get("operator")) == _canonical(operator)
                        and (not item.get("product_ref")
                             or _matches_signal_product(
                                 {"product_ref": item.get("product_ref")}, signal_ref,
                             ))
                    ), None)
                    if definition is not None:
                        plan = definition["plan"]
                        plan_key = _canonical({
                            "plan": plan, "contract_uid": uid,
                            "asof_day": asof_day.isoformat(), "exact_day": exact_day,
                            "product_ref": signal_ref.product_ref,
                        })
                        evaluated = evaluation_cache.get(plan_key)
                        if evaluated is None:
                            evaluated = _evaluate_plan(
                                definition, uid, asof_day, panels, native_refs,
                                signal_ref, history_rows=history_rows_by_plan[id(plan)],
                                exact_day=exact_day,
                            )
                            evaluation_cache[plan_key] = evaluated
                            rust_evaluations += 1
                        pair[side], evaluation_days[side] = evaluated
                        continue
                    native_column = _native_selector_column(role, operator)
                    if native_column is not None:
                        matches = [
                            item for item in native_refs
                            if _matches_signal_product(item, signal_ref)
                            and str(item.get("column", "")).upper() == native_column
                        ]
                        if len(matches) > 1:
                            raise ValueError(
                                f"native {role} selector has multiple source bindings"
                            )
                        if matches:
                            panel = panels.get(_input_key(matches[0]))
                            if panel is None:
                                raise ValueError(
                                    f"native {role} selector has no staged history panel"
                                )
                            pair[side], evaluation_days[side] = _previous_value(
                                panel, uid, asof_day, exact_day=exact_day,
                            )
                            continue
                if any(value is None for value in pair):
                    continue
                first_day, second_day = evaluation_days
                if first_day is not None and second_day is not None and first_day != second_day:
                    raise ValueError(
                        f"{old_uid} to {new_uid}: ratio inputs use different trading days "
                        f"({first_day}, {second_day})"
                    )
                numerator, denominator = (Decimal(str(value)) for value in pair)
                if (not numerator.is_finite() or not denominator.is_finite()
                        or denominator == 0):
                    raise ValueError("roll adjustment ratio inputs are not finite/non-zero")
                overrides.setdefault(signal_ref.product_ref, {})[(
                    new_uid, int(route["effective_at_ns"]), selector,
                )] = (str(numerator), str(denominator))
    return overrides, {
        "source_rows": all_rows,
        "source_bytes": total_bytes,
        "source_reader_calls": reader_calls,
        "rust_plan_evaluations": rust_evaluations,
        "input_gather_seconds": round(time.perf_counter() - started, 6),
    }
