"""Read frozen account balances from a retained Nautilus backtest ledger."""

from __future__ import annotations

import click

from tools.cli.core.context import client_from_config
from tools.cli.core.errors import friendly_errors
from tools.cli.core.json_output import echo_json
from tools.cli.job_execution_ledgers import account_ledger_page, retained_account_ledger
from tools.cli.job_orders_display import print_table


@click.command("account")
@click.argument("job_id")
@click.option("--account", default="", help="按原生账户 ID 精确筛选。")
@click.option("--currency", default="", help="按币种代码筛选。")
@click.option("--limit", type=click.IntRange(1, 1000), default=100, show_default=True)
@click.option("--offset", type=click.IntRange(min=0), default=0)
@click.option("--json", "as_json", is_flag=True)
@friendly_errors
def job_account(job_id: str, account: str, currency: str, limit: int, offset: int, as_json: bool) -> None:
    """List retained native account balance events."""
    client = client_from_config()
    name = retained_account_ledger(client.list_job_artifacts(job_id))
    if not name:
        raise click.ClickException("任务未保留账户账本。提交新回测时请选择 --output backtest_account。")
    page = account_ledger_page(
        client, job_id, name, limit=limit, offset=offset, account=account, currency=currency.upper(),
    )
    rows = page.rows
    for row in rows:
        row["ts_event"] = row.pop("")
    if as_json:
        echo_json({"job_id": job_id, "accounts": rows, "next_offset": page.next_offset})
    else:
        print_table(rows, ("ts_event", "account_id", "currency", "total", "locked", "free"))
        if page.next_offset is not None:
            click.echo(f"下一页：--offset {page.next_offset}")
