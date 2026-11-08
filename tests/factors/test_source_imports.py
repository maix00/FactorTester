from __future__ import annotations

import importlib.util

import pytest

from server.modules.custom_factors.catalog import _load_factor_family_from_source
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

    assert normalized.startswith("from tools.factors.expr import (\n")
    assert normalized.endswith("class Example(FactorExpr):\n    pass\n")
    assert normalize_factor_source_imports(normalized) == normalized


def test_factor_loader_executes_saved_source_after_import_normalization() -> None:
    source = """\
from tools.factors import FactorFamily
from tools.factors.FactorExpr import CLOSE, DataFreq

class SavedFactor(FactorFamily):
    @staticmethod
    def factor_expr():
        return CLOSE
"""

    factor_type, _ = _load_factor_family_from_source(source, "saved_factor_import")

    assert factor_type is not None
    assert factor_type().expr is not None


@pytest.mark.parametrize(
    ("legacy_module", "host_module"),
    [
        ("tools.factors.expr.core", "tools.factors.host.expression"),
        ("tools.factors.expr.leaf", "tools.factors.host.refs"),
        ("tools.factors.expr.presentation", "tools.factors.host.presentation"),
    ],
)
def test_normalize_retired_expression_adapter_imports(
    legacy_module: str,
    host_module: str,
) -> None:
    source = f"from {legacy_module} import Adapter\n"

    assert normalize_factor_source_imports(source) == (
        f"from {host_module} import Adapter\n"
    )


def test_bare_legacy_module_import_is_rejected_with_migration_guidance() -> None:
    with pytest.raises(ValueError, match="import names from tools.factors.expr"):
        normalize_factor_source_imports("import tools.factors.FactorExpr\n")


@pytest.mark.parametrize(
    ("legacy_module", "host_module"),
    [
        (
            "tools.factors.adapters.groupby_scope",
            "tools.factors.host.scopes.groupby",
        ),
        (
            "tools.factors.adapters.host_rolling_op",
            "tools.factors.host.rolling.op",
        ),
        (
            "tools.factors.adapters.rolling_builder",
            "tools.factors.host.rolling.builder",
        ),
        (
            "tools.factors.adapters.lookback_scope",
            "tools.factors.host.scopes.lookback",
        ),
    ],
)
def test_normalize_legacy_adapter_imports(
    legacy_module: str,
    host_module: str,
) -> None:
    source = f"from {legacy_module} import Adapter\n"

    assert normalize_factor_source_imports(source) == (
        f"from {host_module} import Adapter\n"
    )


def test_normalize_aliased_adapter_module_import() -> None:
    source = "import tools.factors.adapters.signal_align as signal_align\n"

    assert normalize_factor_source_imports(source) == (
        "import tools.factors.host.signal_align as signal_align\n"
    )


def test_bare_legacy_adapter_import_is_rejected() -> None:
    with pytest.raises(ValueError, match="explicit from-import"):
        normalize_factor_source_imports("import tools.factors.adapters.shift\n")


def test_cross_sectional_implementation_lives_outside_expr_package() -> None:
    assert importlib.util.find_spec("tools.factors.expr.cross_sectional") is None
    assert importlib.util.find_spec("tools.factors.host.cross_sectional") is not None


def test_expression_runtime_and_trade_research_refs_live_in_host_layer() -> None:
    assert importlib.util.find_spec("tools.factors.expr.core") is None
    assert importlib.util.find_spec("tools.factors.expr.leaf") is None
    assert importlib.util.find_spec("tools.factors.host.expression") is not None
    assert importlib.util.find_spec("tools.factors.host.refs") is not None


def test_rolling_implementation_lives_in_alpha_host_binding_layer() -> None:
    from tools.factors import expr
    from alpha.factor import RollingOp
    from tools.factors.host.rolling.op import HostRollingOp

    assert not hasattr(expr, "RollingOp")
    assert importlib.util.find_spec("tools.factors.adapters") is None
    assert importlib.util.find_spec("tools.factors.host") is not None
    assert issubclass(HostRollingOp, RollingOp)


def test_term_structure_implementation_lives_outside_expr_package() -> None:
    from tools.factors import expr

    assert importlib.util.find_spec("tools.factors.expr.term_structure") is None
    assert importlib.util.find_spec("tools.factors.host.term_structure") is not None
    assert not hasattr(expr, "TermStructureOp")


def test_bar_search_implementation_lives_outside_expr_package() -> None:
    from tools.factors import expr

    assert importlib.util.find_spec("tools.factors.expr.bar_search") is None
    assert importlib.util.find_spec("tools.factors.host.bar_search") is not None
    assert not hasattr(expr, "BarSinceOp")
    assert not hasattr(expr, "BarDistanceOp")


def test_group_scope_builder_is_owned_by_alpha_and_host_adapter_is_separate() -> None:
    from alpha.factor.scope import GroupByScopeExpr as AlphaGroupByScopeExpr
    from tools.factors.host.scopes.groupby import (
        GroupByScopeExprAdapter,
        GroupByScopeOp,
    )

    assert importlib.util.find_spec("tools.factors.expr.groupby_scope") is None
    assert AlphaGroupByScopeExpr.__module__ == "alpha.factor.scope"
    assert GroupByScopeExprAdapter.__module__ == "tools.factors.host.scopes.groupby"
    assert GroupByScopeOp.__module__ == "tools.factors.host.scopes.groupby"


def test_panel_timeline_adapter_lives_in_the_evaluation_layer() -> None:
    assert importlib.util.find_spec("tools.factors.expr.timeline") is None
    assert importlib.util.find_spec("tools.factors.evaluation.timeline") is not None


def test_signal_alignment_operator_lives_in_adapter_layer() -> None:
    import importlib

    from tools.factors.host.signal_align import SignalAlign
    from tools.factors.evaluation.signal_alignment import signal_align

    assert SignalAlign.__module__ == "tools.factors.host.signal_align"
    assert importlib.util.find_spec("tools.factors.expr.signal_align") is None
    assert importlib.util.find_spec("tools.factors.evaluation.signal_alignment") is not None
    assert not hasattr(importlib.import_module("tools.factors.evaluation.signal_alignment"), "SignalAlign")
    assert callable(signal_align)
