from alpha.factor import CANDIDATE, CURRENT, MatchValueRef
import importlib.util

from alpha.factor import CANDIDATE as EXPR_CANDIDATE
from alpha.factor import CURRENT as EXPR_CURRENT
from alpha.factor import MatchValueRef as EXPR_MATCH_VALUE_REF


def test_trade_research_exports_alpha_owned_match_references():
    assert EXPR_MATCH_VALUE_REF is MatchValueRef
    assert EXPR_CURRENT is CURRENT
    assert EXPR_CANDIDATE is CANDIDATE
    assert CURRENT.kind == "current"
    assert CANDIDATE.kind == "candidate"


def test_alpha_match_predicates_keep_vendor_expression_nodes():
    from alpha.factor import CompositeExpr as AlphaCompositeExpr

    predicate = CANDIDATE < CURRENT
    assert isinstance(predicate, AlphaCompositeExpr)
    assert predicate._structural_key()[0] == "alpha.factor.CompositeExpr"


def test_old_trade_research_match_reference_module_is_removed():
    try:
        legacy_expr_spec = importlib.util.find_spec("tools.factors.expr")
    except ModuleNotFoundError:
        legacy_expr_spec = None
    assert legacy_expr_spec is None
