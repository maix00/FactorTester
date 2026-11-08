"""Adapt TradeResearch source objects to Alpha's batch input protocol."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np
import pandas as pd


def _expression_nodes(expressions: Iterable[Any]):
    seen = set()

    def visit(node):
        key = node._structural_key()
        if key in seen:
            return
        seen.add(key)
        yield node
        for child in getattr(node, "_operands", ()):
            yield from visit(child)

    for expression in expressions:
        yield from visit(expression)


def _source_frame(product: Any, frequency: Any, preloaded: dict) -> pd.DataFrame | None:
    name = getattr(frequency, "name", str(frequency))
    frame = preloaded.get((product, name), preloaded.get(product))
    if frame is not None:
        return frame
    getter = getattr(product, "get_some_data", None)
    if not callable(getter):
        return None
    try:
        frame = getter(frequency, copy=False)
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return frame if isinstance(frame, pd.DataFrame) and not frame.empty else None


def _day_labels(index: pd.Index) -> pd.DatetimeIndex:
    if isinstance(index, pd.MultiIndex):
        level = next(
            (i for i, name in enumerate(index.names)
             if name and str(name).upper().startswith("DAY")),
            0,
        )
        values = pd.to_datetime(index.get_level_values(level))
    else:
        values = pd.to_datetime(index)
    labels = pd.DatetimeIndex(values)
    if labels.tz is not None:
        labels = labels.tz_localize(None)
    return labels.normalize()


def _curve_snapshots(product: Any, frame: pd.DataFrame, slots: int):
    from alpha.factor.inputs import TermCurve, TermPoint
    from tools.products.AdjustableTermStructure import (
        TERM_DAYS_TO_MATURITY_COL,
        TERM_MATURITY_COL,
        TERM_RANK_COL,
    )
    from tools.data.types import finest_index

    labels = _day_labels(frame.index)
    timestamps = finest_index(frame.index) if isinstance(frame.index, pd.MultiIndex) else frame.index
    snapshots = {}
    get_batch = getattr(product, "get_term_structures", None)
    days = labels.unique()
    if callable(get_batch):
        curves = get_batch(days, depth=slots)
    else:
        getter = getattr(product, "get_term_structure", None)
        curves = {
            day: getter(day, depth=slots)
            for day in days
        } if callable(getter) else {}

    curves_by_day = {
        pd.Timestamp(day).normalize(): curve for day, curve in curves.items()
    }
    for day in days.unique():
        normalized_day = pd.Timestamp(day).normalize()
        curve = curves_by_day.get(normalized_day, pd.DataFrame())
        if not isinstance(curve, pd.DataFrame):
            curve = pd.DataFrame(curve)
        if TERM_RANK_COL in curve:
            curve = curve.sort_values(TERM_RANK_COL, kind="stable")
        points = []
        for fallback_rank, (_, row) in enumerate(curve.head(slots).iterrows()):
            values = {}
            for column, value in row.items():
                if column in {TERM_RANK_COL, TERM_DAYS_TO_MATURITY_COL, TERM_MATURITY_COL}:
                    continue
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue
                if np.isfinite(number):
                    values[str(column)] = number
            maturity_days = row.get(TERM_DAYS_TO_MATURITY_COL)
            rank = row.get(TERM_RANK_COL, fallback_rank)
            points.append(TermPoint(
                values,
                days_to_maturity=(None if pd.isna(maturity_days) else float(maturity_days)),
                rank=int(rank),
            ))
        selected = timestamps[labels == normalized_day]
        available_at = int(selected.min().value) if len(selected) else int(normalized_day.value)
        snapshots[normalized_day] = TermCurve(
            str(product), tuple(points), available_at_ns=available_at,
        )
    return tuple(snapshots[day] for day in sorted(snapshots))


def alpha_batch_inputs(ctx: Any, expressions: Iterable[Any]):
    """Return preloaded panels, timeline, and Alpha term-curve snapshots."""
    from alpha.factor.operators.term_structure import TermStructureExpr, term_plan_fields
    from tools.data.types import DataColumnRef
    from tools.factors.host.refs import ColumnRef
    from tools.factors.evaluation.column_inputs import evaluate_column_input

    preloaded = dict(ctx.preloaded or {})
    column_inputs = {}
    graph = tuple(_expression_nodes(expressions))
    bundle_columns = [
        node for node in graph
        if isinstance(node, ColumnRef) and isinstance(node.column, DataColumnRef)
    ]
    for node in bundle_columns:
        frame = evaluate_column_input(node, ctx)
        column_inputs[node._structural_key()] = frame
        for product in ctx.products:
            source_frame = frame[[product]]
            key = (product, getattr(ctx.freq, "name", str(ctx.freq)))
            existing_keys = [candidate for candidate in (product, key) if candidate in preloaded]
            for existing_key in existing_keys or [key]:
                existing = preloaded.get(existing_key)
                if existing is None:
                    preloaded[existing_key] = pd.DataFrame(index=source_frame.index)
                elif not existing.index.equals(source_frame.index):
                    index = existing.index.union(source_frame.index, sort=False)
                    preloaded[existing_key] = existing.reindex(index=index)

    term_nodes = [
        node for node in graph
        if isinstance(node, TermStructureExpr)
        and term_plan_fields(node) is not None
    ]
    term_curves = {}
    timeline = ctx.panel_timeline
    if term_nodes:
        slots_by_column: dict[str, int] = {}
        for node in term_nodes:
            near, far, depth, column = term_plan_fields(node)
            slots_by_column[column] = max(
                slots_by_column.get(column, 0), near + 1, far + 1, depth,
            )
        slots = max(slots_by_column.values(), default=1)
        for product in ctx.products:
            frame = _source_frame(product, ctx.freq, preloaded)
            if frame is None:
                continue
            preloaded.setdefault((product, getattr(ctx.freq, "name", str(ctx.freq))), frame)
            term_curves[product] = _curve_snapshots(product, frame, slots)

    if preloaded and (timeline is None or bundle_columns):
        from tools.factors.evaluation.timeline import build_panel_timeline

        rebuilt = build_panel_timeline(tuple(ctx.products), ctx.freq, preloaded)
        if timeline is None:
            timeline = rebuilt
        elif not timeline.index.equals(rebuilt.index):
            from alpha.factor.timeline import from_observed

            previous_days = pd.Series(
                np.asarray(timeline.trading_days), index=timeline.index,
            )
            rebuilt_days = pd.Series(
                np.asarray(rebuilt.trading_days), index=rebuilt.index,
            )
            trading_days = previous_days.reindex(rebuilt.index)
            trading_days = trading_days.where(trading_days.notna(), rebuilt_days)
            timeline = from_observed(
                rebuilt.index, tuple(ctx.products), trading_days.to_numpy(),
                rebuilt.observed, times=rebuilt.times_ns,
            )
    return preloaded, timeline, term_curves, column_inputs
