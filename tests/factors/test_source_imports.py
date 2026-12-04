from __future__ import annotations

import importlib.util

import pytest

from tools.factors.source_loading import load_factor_family_from_source
from tools.factors.source_imports import normalize_factor_source_imports


def test_normalize_legacy_expression_import_without_reformatting_source() -> None:
    source = (
        "from tools.factors.FactorExpr import (\n"
        "    FactorExpr,\n"
        ")\n"
        "class Example(FactorExpr):\n"
        "    pass\n"
    )

    normalized = normalize_factor_source_imports(source)

    assert normalized.startswith("from alpha.factor import FactorExpr\n")
    assert normalized.endswith("class Example(FactorExpr):\n    pass\n")
    assert normalize_factor_source_imports(normalized) == normalized


def test_normalize_mixed_legacy_expression_imports_by_owner() -> None:
    source = "from tools.factors.expr import FactorExpr, ColumnRef, CLOSE, where\n"

    assert normalize_factor_source_imports(source) == (
        "from alpha.factor import FactorExpr\n"
        "from tools.factors.authoring import (\n"
        "    ColumnRef,\n"
        "    where,\n"
        ")\n"
        "from tools.factors.adapters.alpha.columns import CLOSE\n"
    )


def test_factor_loader_executes_saved_source_after_import_normalization() -> None:
    source = """\
from tools.factors import FactorFamily
from tools.factors.FactorExpr import DataFreq
from tools.factors.host.columns import CLOSE

class SavedFactor(FactorFamily):
    @staticmethod
    def factor_expr():
        return CLOSE
"""

    factor_type, _ = load_factor_family_from_source(source, "saved_factor_import")

    assert factor_type is not None
    assert factor_type().expr is not None


@pytest.mark.parametrize(
    ("legacy_module", "adapter_module"),
    [
        ("tools.factors.expr.core", "tools.factors.adapters.alpha.expression"),
        ("tools.factors.expr.leaf", "tools.factors.adapters.alpha.refs"),
        ("tools.factors.expr.presentation", "tools.factors.adapters.alpha.presentation"),
    ],
)
def test_normalize_retired_expression_adapter_imports(
    legacy_module: str,
    adapter_module: str,
) -> None:
    source = f"from {legacy_module} import Adapter\n"

    assert normalize_factor_source_imports(source) == (
        f"from {adapter_module} import Adapter\n"
    )


def test_bare_legacy_module_import_is_rejected_with_migration_guidance() -> None:
    with pytest.raises(ValueError, match="import explicit names"):
        normalize_factor_source_imports("import tools.factors.FactorExpr\n")

    with pytest.raises(ValueError, match="import explicit names"):
        normalize_factor_source_imports("import tools.factors.expr as expr\n")


@pytest.mark.parametrize(
    ("legacy_module", "adapter_module"),
    [
        (
            "tools.factors.adapters.groupby_scope",
            "tools.factors.adapters.alpha.scopes.groupby",
        ),
        (
            "tools.factors.adapters.host_rolling_op",
            "tools.factors.adapters.alpha.rolling.op",
        ),
        (
            "tools.factors.adapters.rolling_builder",
            "tools.factors.adapters.alpha.rolling.builder",
        ),
        (
            "tools.factors.adapters.lookback_scope",
            "tools.factors.adapters.alpha.scopes.lookback",
        ),
    ],
)
def test_normalize_legacy_adapter_imports(
    legacy_module: str,
    adapter_module: str,
) -> None:
    source = f"from {legacy_module} import Adapter\n"

    assert normalize_factor_source_imports(source) == (
        f"from {adapter_module} import Adapter\n"
    )


@pytest.mark.parametrize(
    ("old_module", "symbol"),
    [
        ("columns", "CLOSE"),
        ("expression", "EvaluateContext"),
        ("rolling.builder", "RollingBuilderAdapter"),
        ("scopes.groupby", "GroupByScopeExprAdapter"),
        ("signal_align", "SignalAlign"),
    ],
)
def test_normalize_retired_host_adapter_imports_to_alpha_adapter_layer(
    old_module: str, symbol: str,
) -> None:
    source = f"from tools.factors.host.{old_module} import {symbol}\n"
    assert normalize_factor_source_imports(source) == (
        f"from tools.factors.adapters.alpha.{old_module} import {symbol}\n"
    )


def test_normalize_current_alpha_adapter_import_is_idempotent() -> None:
    source = "from tools.factors.adapters.alpha.signal_align import SignalAlign\n"

    assert normalize_factor_source_imports(source) == source


def test_normalize_previous_authoring_facade_to_public_authoring_module() -> None:
    source = "from tools.factors.adapters.alpha.authoring import ColumnRef, where\n"

    assert normalize_factor_source_imports(source) == (
        "from tools.factors.authoring import ColumnRef, where\n"
    )


def test_normalize_legacy_flat_authoring_facade_to_public_authoring_module() -> None:
    source = "from tools.factors.adapters.authoring import ColumnRef\n"

    assert normalize_factor_source_imports(source) == (
        "from tools.factors.authoring import ColumnRef\n"
    )


def test_normalize_aliased_adapter_module_import() -> None:
    source = "import tools.factors.adapters.signal_align as signal_align\n"

    assert normalize_factor_source_imports(source) == (
        "import tools.factors.adapters.alpha.signal_align as signal_align\n"
    )


def test_bare_legacy_adapter_import_is_rejected() -> None:
    with pytest.raises(ValueError, match="explicit from-import"):
        normalize_factor_source_imports("import tools.factors.adapters.shift\n")


def test_cross_sectional_implementation_lives_outside_expr_package() -> None:
    assert _find_spec("tools.factors.expr") is None
    assert importlib.util.find_spec("tools.factors.adapters.alpha.cross_sectional") is not None


def test_expression_runtime_and_trade_research_refs_live_in_adapter_layer() -> None:
    assert _find_spec("tools.factors.expr") is None
    assert importlib.util.find_spec("tools.factors.adapters.alpha.expression") is not None
    assert importlib.util.find_spec("tools.factors.adapters.alpha.refs") is not None
    assert _find_spec("tools.factors.host") is None


def test_public_authoring_facade_sits_above_adapter_implementations() -> None:
    assert importlib.util.find_spec("tools.factors.authoring") is not None
    assert _find_spec("tools.factors.adapters.alpha.authoring") is None


def test_rolling_implementation_lives_in_alpha_adapter_layer() -> None:
    from alpha.factor import RollingOp

    from tools.factors.adapters.alpha.rolling.op import HostRollingOp

    assert _find_spec("tools.factors.expr") is None
    assert importlib.util.find_spec("tools.factors.adapters") is not None
    assert importlib.util.find_spec("tools.factors.adapters.alpha") is not None
    assert _find_spec("tools.factors.host.rolling.op") is None
    assert issubclass(HostRollingOp, RollingOp)


def test_term_structure_implementation_lives_outside_expr_package() -> None:
    assert _find_spec("tools.factors.expr") is None
    assert importlib.util.find_spec("tools.factors.adapters.alpha.term_structure") is not None


def test_bar_search_implementation_lives_outside_expr_package() -> None:
    assert _find_spec("tools.factors.expr") is None
    assert importlib.util.find_spec("tools.factors.adapters.alpha.bar_search") is not None


def test_group_scope_builder_is_owned_by_alpha_and_adapter_is_separate() -> None:
    from alpha.factor.scope import GroupByScopeExpr as AlphaGroupByScopeExpr

    from tools.factors.adapters.alpha.scopes.groupby import (
        GroupByScopeExprAdapter,
        GroupByScopeOp,
    )

    assert _find_spec("tools.factors.expr") is None
    assert AlphaGroupByScopeExpr.__module__ == "alpha.factor.scope"
    assert GroupByScopeExprAdapter.__module__ == "tools.factors.adapters.alpha.scopes.groupby"
    assert GroupByScopeOp.__module__ == "tools.factors.adapters.alpha.scopes.groupby"


def test_panel_timeline_adapter_lives_in_alpha_input_layer() -> None:
    assert _find_spec("tools.factors.expr") is None
    assert importlib.util.find_spec("tools.factors.adapters.alpha.inputs.timeline") is not None


def test_signal_alignment_operator_lives_in_adapter_layer() -> None:
    from alpha.factor import SignalAlign as AlphaSignalAlign

    from tools.factors.adapters.alpha.signal_align import SignalAlign

    assert SignalAlign.__module__ == "tools.factors.adapters.alpha.signal_align"
    assert issubclass(SignalAlign, AlphaSignalAlign)
    assert _find_spec("tools.factors.expr") is None
    assert importlib.util.find_spec("tools.factors.evaluation") is None


def _find_spec(module_name: str):
    try:
        return importlib.util.find_spec(module_name)
    except ModuleNotFoundError:
        return None


def test_migrate_multiline_adapter_import_without_losing_names() -> None:
    source = "from tools.factors.host.columns import (\n    CLOSE,  # keep\n    OPEN,\n)\n"
    migrated = normalize_factor_source_imports(source)
    assert migrated == source.replace("tools.factors.host", "tools.factors.adapters.alpha")
    namespace = {}
    exec(migrated, namespace)
    assert {"CLOSE", "OPEN"} <= namespace.keys()


def test_migrate_inline_factor_import_and_each_aliased_module() -> None:
    source = (
        "账户 = True; from tools.factors.expr import FactorExpr, CLOSE; marker = 'kept'\n"
        "import tools.factors.host.columns as columns, tools.factors.host.refs as refs\n"
    )
    migrated = normalize_factor_source_imports(source)
    namespace = {}
    exec(migrated, namespace)
    assert namespace["marker"] == "kept"
    assert namespace["CLOSE"] is namespace["columns"].CLOSE
    assert namespace["refs"].__name__ == "tools.factors.adapters.alpha.refs"
    assert normalize_factor_source_imports(migrated) == migrated


def test_normalize_archived_factor_identity_import():
    source = "from tools.factors.formula_identity import require_frozen_factor as check\n"

    assert normalize_factor_source_imports(source) == (
        "from tools.cli.identities.factor import require_frozen_factor as check\n"
    )
