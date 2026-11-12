from __future__ import annotations

from alpha.factor import TERM_DEPTH_OPS, TERM_PAIR_OPS, TERM_RANK_OPS
from alpha.factor.operators.term_structure import TermStructureExpr
from server.services.factor_registry import get_factor_family_instance
from tools.data.types import DataColumn
from tools.factors.adapters.alpha.authoring import ParamRef


def test_public_carry_family_has_term_structure_signal_semantics():
    family = get_factor_family_instance("$COMMON:Carry", username="tester")

    assert TermStructureExpr._PAIR_OPS is TERM_PAIR_OPS
    assert TermStructureExpr._DEPTH_OPS is TERM_DEPTH_OPS
    assert TermStructureExpr._RANK_OPS is TERM_RANK_OPS

    expr = family._expr
    assert isinstance(expr, TermStructureExpr)
    assert expr.op == "term_carry_annualized"
    assert expr.near_rank == 0
    assert expr.far_rank == 1
    assert isinstance(expr.column, ParamRef)
    assert expr.column.param.default_value == DataColumn.CLOSE


def test_carry_alias_keeps_price_and_signal_frequency_parameters():
    family = get_factor_family_instance("$COMMON:Carry", username="tester")

    factor = family.get_factor(**{"P": "C", "$F": "1d"})

    assert factor.alias == "Carry|P:C|$F:1d"
