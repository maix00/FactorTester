"""Inspect and configure manifest-registered strategy intent policies."""

from __future__ import annotations

import json
from typing import Any

import click

from tools.cli.core.context import client_from_config
from tools.cli.core.errors import friendly_errors
from tools.cli.core.strategy_intent import (
    configure_strategy,
    parse_bindings,
    strategy_rows,
)
from tools.cli.state import load_state, save_state


@click.group("intent")
def strategy_intent() -> None:
    """Inspect and configure registered strategy intent policies."""


@strategy_intent.command("describe")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def describe_strategy_intent(as_json: bool) -> None:
    templates = client_from_config().list_factor_strategy_templates()
    if as_json:
        click.echo(_json({"templates": templates}))
        return
    for template in templates:
        roles = ", ".join(role["key"] for role in template["factor_roles"])
        click.echo(f"{template['template_ref']} ({template['name']}) · {roles}")


@strategy_intent.command("show")
@click.option("--group", "group_id", default="", help="只显示指定策略 ID。")
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def show_strategy_intent(group_id: str, as_json: bool) -> None:
    state, configuration = _configuration()
    rows = strategy_rows(configuration["payload"])
    if group_id:
        rows = [row for row in rows if row["strategy_id"] == group_id]
        if not rows:
            raise click.ClickException(f"unknown strategy: {group_id}")
    payload = {"workspace_id": state.workspace_id, "revision": configuration["revision"], "strategies": rows}
    if as_json:
        click.echo(_json(payload))
        return
    for row in rows:
        roles = ", ".join(f"{role}={ref}" for role, ref in row["factor_bindings"].items())
        click.echo(f"{row['strategy_id']} {row['template_ref']} · {row['product_group_ref']} · {roles}")


@strategy_intent.command("configure")
@click.argument("strategy_id")
@click.option("--template", "template_ref", default="", help="创建策略时选择的公开模板引用。")
@click.option("--product-group", "product_group_ref", default="", help="策略使用的产品组引用。")
@click.option("--role", "roles", multiple=True, help="绑定 ROLE=FACTOR_REF，可重复。")
@click.option("--parameter", "parameters", multiple=True, help="设置 KEY=VALUE，支持 JSON 值。")
@click.option("--clear-role", "clear_roles", multiple=True, help="清除角色绑定，可重复。")
@click.option("--screen-rule", type=click.Choice(["disabled", "gte", "lte", "between"]))
@click.option("--screen-lower", type=float)
@click.option("--screen-upper", type=float)
@click.option("--allocation-policy", type=click.Choice(["equal_notional", "inverse_volatility", "equal_margin", "factor_sizing"]))
@click.option("--sizing-transform", type=click.Choice(["proportional", "inverse"]))
@click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON。")
@friendly_errors
def configure_strategy_intent(
    strategy_id: str, template_ref: str, product_group_ref: str,
    roles: tuple[str, ...], clear_roles: tuple[str, ...], parameters: tuple[str, ...],
    screen_rule: str | None, screen_lower: float | None, screen_upper: float | None,
    allocation_policy: str | None, sizing_transform: str | None, as_json: bool,
) -> None:
    if not any((template_ref, product_group_ref, roles, clear_roles, parameters)) and all(value is None for value in (
        screen_rule, screen_lower, screen_upper, allocation_policy, sizing_transform,
    )):
        raise click.ClickException("至少提供一个角色绑定、清除项或 policy 设置")
    client = client_from_config()
    state, configuration = _configuration(client)
    plan = configuration.get("execution_plan")
    current = plan["run_spec"]["configuration"] if plan else configuration["payload"]
    payload, row = configure_strategy(
        current, client.list_factor_strategy_templates(), strategy_id,
        bindings=parse_bindings(roles), clear_roles=clear_roles,
        template_ref=template_ref, product_group_ref=product_group_ref,
        settings={
            **_parameters(parameters),
            **{key: value for key, value in {
                "screen_rule": screen_rule, "screen_lower": screen_lower,
                "screen_upper": screen_upper, "allocation_policy": allocation_policy,
                "sizing_transform": sizing_transform,
            }.items() if value is not None},
        },
    )
    if plan:
        execution = dict(plan["execution"])
        execution.pop("resolved", None)
        execution.pop("resolved_ref", None)
        document = {"execution_plan": {
            **plan,
            "run_spec": {**plan["run_spec"], "configuration": payload},
            "execution": execution,
        }}
    else:
        document = {"payload": payload}
    updated = client.update_workspace_configuration(
        state.workspace_id, expected_revision=int(configuration["revision"]), **document,
    )
    state.configuration_revision = int(updated["revision"])
    save_state(state)
    result = {"workspace_id": state.workspace_id, "revision": state.configuration_revision, "strategy": row}
    click.echo(_json(result) if as_json else f"{strategy_id} updated revision={state.configuration_revision}")


def _parameters(values: tuple[str, ...]) -> dict[str, Any]:
    result = {}
    for raw in values:
        key, separator, value = raw.partition("=")
        key = key.strip()
        if not separator or not key or not value.strip() or key in result:
            raise ValueError("--parameter must set each KEY=VALUE once")
        try:
            result[key] = json.loads(value)
        except json.JSONDecodeError:
            result[key] = value
    return result


def _configuration(client=None):
    state = load_state()
    if not state.workspace_id:
        raise click.ClickException("尚未选择 research workspace；请先运行 traderesearch workspace create/use")
    return state, (client or client_from_config()).get_workspace_configuration(state.workspace_id)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
