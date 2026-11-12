"""Static authoring metadata for the custom factor visual editor."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

_CATALOG_PATH = Path(__file__).with_name("operator_catalog.json")
_OPERATOR_GROUPS: list[dict[str, Any]] = json.loads(
    _CATALOG_PATH.read_text(encoding="utf-8"),
)


def operator_groups() -> list[dict[str, Any]]:
    """Return a detached catalog so request consumers cannot mutate shared state."""
    return deepcopy(_OPERATOR_GROUPS)
