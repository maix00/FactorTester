"""Inspect retained Nautilus execution ledgers and historical order groups."""

from __future__ import annotations

import click

from tools.cli.core.context import client_from_config
from tools.cli.core.errors import friendly_errors
from tools.cli.core.json_output import echo_json
from tools.cli.historical_order_audit import group_detail, group_rows
from tools.cli.job_execution_ledgers import execution_ledger_page, retained_execution_ledgers
from tools.cli.job_orders_display import print_group_detail, print_group_rows, print_table

_TABLE_FIELDS = {
    "orders": ("client_order_id", "instrument_id", "strategy_id", "side", "status", "quantity", "filled_qty"),
    "fills": ("trade_id", "instrument_id", "order_side", "last_qty", "last_px", "commission", "ts_event"),
    "events": ("sequence", "type", "ts_event", "reason", "venue_order_id"),
}


def _has_historical_audit(artifacts: list[dict]) -> bool:
    return any(item.get("name") == "order_audit" and item.get("state", "active") == "active"
               for item in artifacts)


def _print_next_offset(next_offset: int | None) -> None:
    if next_offset is not None:
        click.echo(f"下一页：--offset {next_offset}")


@click.command("orders")
@click.argument("job_id")
@click.option("--strategy", default="", help="只显示指定策略。")
@click.option("--limit", type=click.IntRange(1, 1000), default=100, show_default=True, help="原生账本每页行数。")
@click.option("--offset", type=click.IntRange(min=0), default=0, help="跳过指定数量的匹配原生记录。")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def job_orders(job_id: str, strategy: str, limit: int, offset: int, as_json: bool) -> None:
    """List retained native orders or historical OrderGroups."""
    client = client_from_config()
    artifacts = client.list_job_artifacts(job_id)
    files = retained_execution_ledgers(artifacts)
    if "orders" in files:
        page = execution_ledger_page(
            client, job_id, files["orders"], limit=limit, offset=offset, strategy=strategy,
        )
        if as_json:
            echo_json({"job_id": job_id, "orders": page.rows, "next_offset": page.next_offset})
        else:
            print_table(page.rows, _TABLE_FIELDS["orders"])
            _print_next_offset(page.next_offset)
        return
    if not files and _has_historical_audit(artifacts):
        rows = group_rows(client.job_order_audit(job_id), strategy)
        if as_json:
            echo_json({"job_id": job_id, "groups": rows})
        else:
            print_group_rows(rows)
        return
    raise click.ClickException("任务未保留订单账本。提交新回测时请选择 --output backtest_orders。")


@click.command("order")
@click.argument("job_id")
@click.argument("reference")
@click.option("--order-id", default="", help="历史 OrderGroup 内的原子 Order ID。")
@click.option("--limit", type=click.IntRange(1, 1000), default=100, show_default=True, help="各原生账本每页行数。")
@click.option("--offset", type=click.IntRange(min=0), default=0, help="各原生账本跳过的匹配记录数。")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def job_order(job_id: str, reference: str, order_id: str, limit: int, offset: int, as_json: bool) -> None:
    """Show a native client order ID or a historical OrderGroup ID."""
    client = client_from_config()
    artifacts = client.list_job_artifacts(job_id)
    files = retained_execution_ledgers(artifacts)
    if files:
        if order_id:
            raise click.UsageError("原生账本请直接提供 client_order_id。")
        pages = {
            kind: execution_ledger_page(
                client, job_id, name, limit=limit, offset=offset, order=reference,
            )
            for kind, name in files.items()
        }
        if offset == 0 and not any(page.rows for page in pages.values()):
            raise click.ClickException(f"保留的账本中没有订单 {reference!r}。")
        next_offsets = {kind: page.next_offset for kind, page in pages.items()}
        if as_json:
            echo_json({
                "job_id": job_id, "client_order_id": reference,
                "ledgers": {kind: page.rows for kind, page in pages.items()},
                "next_offsets": next_offsets,
            })
        else:
            click.echo(f"client_order_id={reference}")
            for kind, page in pages.items():
                click.echo(f"{kind}:")
                print_table(page.rows, _TABLE_FIELDS[kind], indent="  ")
                _print_next_offset(page.next_offset)
        return
    if _has_historical_audit(artifacts):
        payload = group_detail(client.job_order_audit(job_id), reference, order_id)
        if as_json:
            echo_json({"job_id": job_id, **payload})
        else:
            print_group_detail(payload)
        return
    raise click.ClickException(
        "任务未保留执行账本。提交新回测时请选取 --output backtest_orders、"
        "--output backtest_fills 或 --output backtest_order_events。"
    )


def register_job_order_commands(job_group) -> None:
    job_group.add_command(job_orders)
    job_group.add_command(job_order)
