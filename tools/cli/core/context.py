"""Shared client/state helpers for command modules."""

from __future__ import annotations

import click

from tools.cli.client import FactorTesterClient
from tools.cli.agent_auth import load_capability
from tools.cli.http import ClientConfig, HttpSession, load_config


def requested_ports() -> tuple[int, ...]:
    context = click.get_current_context(silent=True)
    values: list[int] = []
    while context is not None:
        for key in ("ports", "job_ports", "run_ports"):
            values.extend(int(value) for value in (context.params.get(key) or ()))
        context = context.parent
    return tuple(dict.fromkeys(values))


def client_from_config(
    *, persist_cookies: bool | None = None,
) -> FactorTesterClient:
    capability = load_capability()
    try:
        config = load_config()
    except FileNotFoundError:
        if capability is None:
            raise
        config = ClientConfig(base_url=capability.base_url)
    if capability is not None:
        # The Manager-issued local endpoint is authoritative for a server
        # Profile.  It prevents the isolated Agent from falling back to the
        # public endpoint and paying for a network round trip.
        config = ClientConfig(base_url=capability.base_url)
    return FactorTesterClient(
        HttpSession(
            config.base_url,
            agent_capability=capability,
            bearer_token=capability.token if capability else "",
            persist_cookies=(
                capability is None
                if persist_cookies is None
                else persist_cookies and capability is None
            ),
        ),
    )


def ensure_home_module_available(key: str) -> None:
    if any(module["key"] == key for module in client_from_config().list_modules()):
        return
    raise RuntimeError(f"首页没有 {key}；请先运行 traderesearch list 查看可用模块。")
