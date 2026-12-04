"""Shared CLI presentation helpers."""

from __future__ import annotations

from typing import Any

import click


def module_lines(modules: list[dict[str, Any]]) -> list[str]:
    lines: list[str] = []
    for module in modules:
        key = str(module.get("key", ""))
        label = module.get("label", key)
        kind = module.get("kind", "module")
        lines.append(f"- [{kind}] {key}: {label}")
    return lines


def print_home_welcome() -> None:
    click.echo("TradeResearch CLI")
    click.echo("测试任务: traderesearch workspace --help / run --help / job --help")
    click.echo("数据管理: traderesearch product-library --help / factor-library --help")
