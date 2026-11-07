from __future__ import annotations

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
