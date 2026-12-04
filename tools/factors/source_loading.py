"""Load an archived TradeResearch FactorFamily at the Python authoring boundary."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

from tools.factors.source_imports import normalize_factor_source_imports


def load_factor_family_from_source(
    source_code: str, module_name: str,
) -> tuple[type | None, ModuleType | None]:
    """Normalize saved imports before loading a family from a temporary module."""
    if not source_code or not module_name or Path(module_name).name != module_name:
        return None, None
    try:
        from tools.factors import FactorFamily

        with TemporaryDirectory(prefix="factor_source_", ignore_cleanup_errors=True) as directory:
            filename = Path(directory) / f"{module_name}.py"
            filename.write_text(normalize_factor_source_imports(source_code), encoding="utf-8")
            spec = importlib.util.spec_from_file_location(module_name, filename)
            if spec is None or spec.loader is None:
                return None, None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            for name in dir(module):
                candidate = getattr(module, name)
                if (
                    isinstance(candidate, type)
                    and candidate is not FactorFamily
                    and issubclass(candidate, FactorFamily)
                ):
                    return candidate, module
            return None, module
    except Exception:
        return None, None
