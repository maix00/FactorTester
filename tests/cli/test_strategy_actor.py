from __future__ import annotations

import json

import click
from click.testing import CliRunner

from tools.cli.commands.strategy_actor import register_strategy_actor_commands


def test_actor_scaffold_uses_canonical_strategy_package(tmp_path) -> None:
    root = click.Group("root")
    strategy = click.Group("strategy")
    root.add_command(strategy)
    register_strategy_actor_commands(strategy)

    output = tmp_path / "demo"
    result = CliRunner().invoke(
        root,
        ["strategy", "actor", "scaffold", "Demo", "--output", str(output)],
    )

    assert result.exit_code == 0, result.output
    assert (output / "actor.py").read_text(encoding="utf-8").startswith(
        "from tools.strategies.actor import Strategy\n"
    )


def test_actor_inspection_uses_shared_callback_contract(tmp_path) -> None:
    root = click.Group("root")
    strategy = click.Group("strategy")
    root.add_command(strategy)
    register_strategy_actor_commands(strategy)
    source = tmp_path / "actor.py"
    source.write_text(
        "from tools.strategies.actor import Strategy\n"
        "class Demo(Strategy):\n"
        "    def on_bar(self, context, bar):\n"
        "        return None\n"
        "    def on_custom_event(self, context, event):\n"
        "        return None\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        root, ["strategy", "actor", "inspect", str(source), "--json"],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["valid_actor"] is False
    assert payload["classes"][0]["callbacks"] == ["on_bar", "on_custom_event"]
    assert payload["classes"][0]["unknown_callbacks"] == ["on_custom_event"]
