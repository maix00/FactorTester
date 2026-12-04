"""Read order groups retained by historical backtest Jobs."""

from __future__ import annotations

import click


def group_rows(artifact: dict, strategy_filter: str = "") -> list[dict]:
    rows = []
    for strategy_id, audit in sorted((artifact.get("strategies") or {}).items()):
        if strategy_filter and strategy_id != strategy_filter:
            continue
        for group in audit.get("groups") or []:
            rows.append({"strategy_id": strategy_id, **group})
    return rows


def group_detail(artifact: dict, group_id: str, order_id: str = "") -> dict:
    matches = []
    for strategy_id, audit in (artifact.get("strategies") or {}).items():
        group = next((
            row for row in audit.get("groups") or []
            if row.get("order_group_id") == group_id
        ), None)
        if group is not None:
            matches.append((strategy_id, audit, group))
    if len(matches) != 1:
        raise click.ClickException(
            f"order_group_id {group_id!r} {'不存在' if not matches else '不唯一'}"
        )
    strategy_id, audit, group = matches[0]
    order_ids = set(group.get("child_order_ids") or [])
    if order_id:
        if order_id not in order_ids:
            raise click.ClickException(f"Order {order_id!r} 不属于该 OrderGroup")
        order_ids = {order_id}
    fills = [
        row for row in audit.get("fills") or []
        if row.get("order_id") in order_ids
    ]
    fill_ids = {row.get("fill_id") for row in fills}
    return {
        "strategy_id": strategy_id,
        "group": group,
        "orders": filter_rows(audit, "orders", order_ids),
        "attempts": filter_rows(audit, "attempts", order_ids),
        "fills": fills,
        "settlements": [
            row for row in audit.get("settlements") or []
            if row.get("fill_id") in fill_ids
        ],
        "actions": filter_rows(audit, "actions", order_ids),
    }


def filter_rows(audit: dict, key: str, order_ids: set[str]) -> list[dict]:
    return [
        row for row in audit.get(key) or []
        if row.get("order_id") in order_ids
    ]
