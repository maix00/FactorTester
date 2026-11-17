"""Persistent local workspace selection for the TradeResearch CLI."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .http import state_path


@dataclass(slots=True)
class CliState:
    workspace_id: str = ""
    configuration_revision: int = 0


def load_state(path: Path | None = None) -> CliState:
    target = path or state_path()
    if not target.exists():
        return CliState()
    raw = json.loads(target.read_text(encoding="utf-8"))
    return CliState(
        workspace_id=str(raw.get("workspace_id") or ""),
        configuration_revision=int(raw.get("configuration_revision") or 0),
    )


def save_state(state: CliState, path: Path | None = None) -> None:
    target = path or state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf-8")
