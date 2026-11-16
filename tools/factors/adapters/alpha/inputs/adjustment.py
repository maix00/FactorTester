"""Bind the selected data providers' sparse rolls to an Alpha batch timeline."""

from __future__ import annotations

import json
from collections import defaultdict

import pandas as pd

from tools.data.types import DataColumn


def prepare_roll_resolver(products, freq, timeline):
    """Keep one immutable per-policy tape across chunks of the same source panel."""
    if not len(timeline.index):
        return None
    days = pd.DatetimeIndex(timeline.trading_days).tz_localize(None).normalize().as_unit("ns")
    if days.hasnans or not days.is_monotonic_increasing:
        raise ValueError("roll adjustment requires an ordered trading-day timeline")
    times = timeline.times_ns
    first_day, last_day = days[0], days[-1]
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
            for source, group in groups.items():
                rolls = source.read_adjustment_rolls(group, policy=operator)
                if rolls is None:
                    cache[signature] = None
                    return None
                if set(rolls) != set(group):
                    raise ValueError("roll input reader returned a different product set")
                for product in group:
                    events = []
                    for day, old, new in rolls[product]:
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
            cache[signature] = tape
        return cache[signature]

    return resolve
