"""Bind the selected data providers' sparse rolls to an Alpha batch timeline."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict

import pandas as pd

from tools.data.types import DataColumn, DataColumnRef


def matches_precomputed_adjustment(expression, ctx) -> bool:
    """Allow historical reuse only for a Bundle column with identical semantics."""
    from alpha.factor import ColumnRef, bundle_adjustment_policy_matches

    if getattr(ctx, "execution_mode", "backtest") != "backtest":
        return False
    operator = expression.operator.manifest()
    source = expression.bundle_adjusted_data
    return (
        operator.get("reuse_source_data") is True
        and isinstance(source, ColumnRef)
        and isinstance(source.column, DataColumnRef)
        and bundle_adjustment_policy_matches(operator, source.column)
    )


def prepare_roll_resolver(products, freq, timeline, *, receipts, frozen_sources=None):
    """Keep one immutable per-policy tape across chunks of the same source panel."""
    if not len(timeline.index):
        return None
    days = pd.DatetimeIndex(timeline.trading_days).tz_localize(None).normalize().as_unit("ns")
    if days.hasnans or not days.is_monotonic_increasing:
        raise ValueError("roll adjustment requires an ordered trading-day timeline")
    times = timeline.times_ns
    first_day, last_day = days[0], days[-1]
    revisions = (frozen_sources or {}).get("member_revisions", {})
    bindings = (frozen_sources or {}).get("product_members", {})
    groups = defaultdict(dict)
    empty = {}
    for product, observed in zip(products, timeline.observed, strict=True):
        if not observed.any():
            empty[product] = ()
            continue
        view = getattr(product, freq.name, None)
        current_source = getattr(view, "get_current_source", None)
        source = current_source() if callable(current_source) else None
        if not callable(getattr(source, "read_adjustment_rolls", None)):
            return None
        first = int(observed.argmax())
        last = len(observed) - 1 - int(observed[::-1].argmax())
        groups[source][product] = (days[first].date(), days[last].date())
    cache = {}

    def resolve(expression, selected_products):
        if tuple(products) != selected_products:
            raise ValueError("roll inputs differ from the prepared product panel")
        # A native raw column is drawn from the providers in the preload.
        # Typed leaves can refer to another source/node and need a bound reader.
        if not isinstance(getattr(expression.operand, "column", None), DataColumn):
            return None
        operator = expression.operator.manifest()
        signature = json.dumps(operator, sort_keys=True, separators=(",", ":"))
        if signature not in cache:
            tape = dict(empty)
            pending_receipts = []
            for source, group in groups.items():
                kwargs = {}
                if frozen_sources is not None:
                    if any(
                        bindings.get(product.name, {}).get(freq.name) != source.key
                        for product in group
                    ):
                        raise ValueError("IC roll source member differs from its planned product binding")
                    revision = revisions.get(source.key)
                    if not revision:
                        raise ValueError(f"Missing planned IC roll source revision for {source.key}")
                    kwargs["expected_revision"] = revision
                rolls = source.read_adjustment_rolls(group, policy=operator, **kwargs)
                if rolls is None:
                    cache[signature] = None
                    return None
                if set(rolls) != set(group):
                    raise ValueError("roll input reader returned a different product set")
                member_events = []
                window_rolls = 0
                for product, (start, end) in group.items():
                    events = []
                    for day, old, new in rolls[product]:
                        window_rolls += start <= day <= end
                        day = pd.Timestamp(day)
                        if day < first_day:
                            timestamp = int(times[0]) - (first_day - day).value
                        elif day > last_day:
                            timestamp = int(times[-1]) + (day - last_day).value
                        else:
                            row = int(days.searchsorted(day))
                            # On a day-only grid the first label is the date;
                            # on intraday grids this is the first Bar of the
                            # trading session, including an earlier night session.
                            timestamp = int(times[row])
                        events.append((timestamp, old, new))
                    tape[product] = tuple(events)
                    member_events.append((product.name, start.isoformat(), end.isoformat(), events))
                member_events.sort(key=lambda item: item[0])
                encoded = json.dumps(
                    [source.key, operator, member_events], sort_keys=True,
                    separators=(",", ":"), allow_nan=False,
                ).encode()
                pending_receipts.append({
                    "source_member": source.key,
                    "frequency": freq.name,
                    **({"source_revision": revision} if frozen_sources is not None else {}),
                    "operator": operator,
                    "product_count": len(member_events),
                    "rolls_in_observed_windows": window_rolls,
                    "inputs_sha256": hashlib.sha256(encoded).hexdigest(),
                })
            receipts.extend(pending_receipts)
            cache[signature] = tape
        return cache[signature]

    return resolve
