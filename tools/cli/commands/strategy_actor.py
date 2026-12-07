"""Static inspection and scaffolding for user-authored Strategy Actors."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click

from tools.strategy_contract.source_inspection import inspect_source


def register_strategy_actor_commands(strategy_group) -> None:
    actor = click.Group("actor", help="检查或生成独立 Strategy Actor 源码包。")
    strategy_group.add_command(actor)

    @actor.command("inspect")
    @click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    @click.option("--entrypoint", help="源码有多个 Nautilus Strategy 类时指定入口")
    @click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON")
    def inspect_actor(source: Path, entrypoint: str | None, as_json: bool) -> None:
        try:
            inspection = inspect_source(source.read_text(encoding="utf-8"), entrypoint)
        except (OSError, ValueError) as exc:
            raise click.ClickException(f"cannot inspect Nautilus Strategy: {exc}") from exc
        valid = not inspection["unknown_callbacks"]
        _emit({
            **inspection,
            "valid_python": True,
            "valid_actor": valid,
            "valid": valid,
            "path": str(source.resolve()),
            "execution": "static_only",
        }, as_json)

    @actor.command("scaffold")
    @click.argument("name")
    @click.option("--output", required=True, type=click.Path(file_okay=False, path_type=Path))
    @click.option("--event", type=click.Choice(["bar", "market_feed"]), default="bar")
    @click.option("--strategy-id", default=None, help="运行时策略别名，默认使用 Actor 名称")
    @click.option("--workspace", type=click.Choice(["profile", "personal"]), default="profile")
    @click.option("--json", "as_json", is_flag=True, help="输出机器可读 JSON")
    def scaffold_actor(name: str, output: Path, event: str, strategy_id: str | None, workspace: str, as_json: bool) -> None:
        if not name.isidentifier():
            raise click.ClickException("actor name must be a Python identifier")
        target = output.expanduser().resolve()
        target.mkdir(parents=True, exist_ok=False)
        (target / "__init__.py").write_text("", encoding="utf-8")
        if event == "bar":
            data_type, binding = "BarType", "bar_type"
            subscriptions = "        self.subscribe_bars(self.bar_type)\n"
            callbacks = "    def on_bar(self, bar):\n        pass\n"
        else:
            data_type, binding = "InstrumentId", "instrument_id"
            subscriptions = (
                "        self.subscribe_quotes(self.instrument_id)\n"
                "        self.subscribe_trades(self.instrument_id)\n"
            )
            callbacks = (
                "    def on_quote(self, quote):\n        pass\n\n"
                "    def on_trade(self, trade):\n        pass\n"
            )
        source = (
            f"from nautilus_trader.model import {data_type}\n"
            "from nautilus_trader.trading import Strategy, StrategyConfig\n\n\n"
            f"class {name}(Strategy):\n"
            f"    def __init__(self, {binding}: {data_type}, config: StrategyConfig | None = None):\n"
            "        super().__init__(config)\n"
            f"        self.{binding} = {binding}\n\n"
            "    def on_start(self):\n"
            f"{subscriptions}\n"
            f"{callbacks}"
        )
        (target / "actor.py").write_text(source, encoding="utf-8")
        strategy_id = strategy_id or name
        source_prefix = "personal:" if workspace == "personal" else "profile:"
        manifest = {
            "schema_version": 2,
            "kind": "strategy-actor",
            "name": name,
            "source": f"{source_prefix}strategies/{name}/actor.py",
            "workspace": workspace,
            "strategy_id": strategy_id,
            "entrypoint": name,
            "parameters": {},
            "data": {},
            "account": {},
            "execution": {},
            "requirements": {},
        }
        (target / "strategy.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _emit({"created": True, "path": str(target), "manifest": manifest}, as_json)


def _emit(value: Any, as_json: bool) -> None:
    if as_json:
        click.echo(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        click.echo(" · ".join(f"{key}={item}" for key, item in value.items()))
