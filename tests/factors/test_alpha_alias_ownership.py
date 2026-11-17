from __future__ import annotations

from alpha.factor import OperatorExpr

from tools.factors.adapters.alpha.bar_search import BarDistanceOp, BarSinceOp, ScopeLengthDefault
from tools.factors.adapters.alpha.composite import CompositeExprAdapter
from tools.factors.adapters.alpha.conditional import WhereOp
from tools.factors.adapters.alpha.cross_sectional import CrossSectionalExprAdapter
from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr
from tools.factors.adapters.alpha.refs import CategoryBoolRef, ColumnRef, ConstExpr, ParamRef
from tools.factors.adapters.alpha.rolling.builder import RollingBuilderAdapter
from tools.factors.adapters.alpha.rolling.op import HostRollingOp
from tools.factors.adapters.alpha.rolling.windows import WindowBarsExpr
from tools.factors.adapters.alpha.scopes.groupby import GroupByScopeOp
from tools.factors.adapters.alpha.shift import ShiftOp
from tools.factors.adapters.alpha.signal_align import SignalAlign
from tools.factors.adapters.alpha.term_structure import TermStructureExprAdapter


def test_host_factor_adapters_inherit_alpha_alias_implementations():
    adapters = (
        TradeResearchFactorExpr,
        ColumnRef,
        CategoryBoolRef,
        ConstExpr,
        ParamRef,
        CompositeExprAdapter,
        WhereOp,
        ShiftOp,
        CrossSectionalExprAdapter,
        HostRollingOp,
        RollingBuilderAdapter,
        WindowBarsExpr,
        SignalAlign,
        GroupByScopeOp,
        TermStructureExprAdapter,
        BarSinceOp,
        BarDistanceOp,
        ScopeLengthDefault,
    )

    assert all(
        adapter._get_alias.__module__.startswith("alpha.factor")
        for adapter in adapters
    )
    assert GroupByScopeOp.op_name is OperatorExpr.op_name
    assert GroupByScopeOp._structural_key is OperatorExpr._structural_key


def test_host_alias_outputs_keep_existing_factor_spellings():
    close = ColumnRef("CLOSE")

    assert CompositeExprAdapter("add", close, ConstExpr(1))._get_alias() == (
        "ADD_C_1"
    )
    assert WhereOp(close > 0, close, ConstExpr(0))._get_alias() == (
        "WHERE_GT_C_0_C_0"
    )
    assert ShiftOp(2, close)._get_alias() == "shift_C_2"
    assert close.rolling(5).mean()._get_alias() == "rolling_mean_C_5"
    assert RollingBuilderAdapter(close, ConstExpr(5))._get_alias() == "rolling"
    assert WindowBarsExpr(ConstExpr(5))._get_alias() == "BARS_5"
