"""Alpha expression families for cross-sectional IC and forward returns."""

from __future__ import annotations

from tools.factors.FactorFamily import FactorFamily


class CrossSectionIC(FactorFamily):
    """Test-scoped cross-sectional IC family driven by an explicit returns factor."""

    @staticmethod
    def factor_expr():
        from tools.parameters import FactorParam, TypeParam

        FE = FactorParam('FE')
        RE = FactorParam('RE')
        Lag = TypeParam('Lag', default_value=0, typ=int)

        FE = FE.as_intermediate('FE')
        RE = RE.as_intermediate('RE')

        return FE.cs_spearman(RE.shift(-Lag))


class CrossSectionPearsonIC(FactorFamily):
    """Test-scoped cross-sectional Pearson IC family driven by an explicit returns factor."""

    @staticmethod
    def factor_expr():
        from tools.parameters import FactorParam, TypeParam

        FE = FactorParam('FE')
        RE = FactorParam('RE')
        Lag = TypeParam('Lag', default_value=0, typ=int)

        FE = FE.as_intermediate('FE')
        RE = RE.as_intermediate('RE')

        return FE.cs_corr(RE.shift(-Lag))


class NextReturns(FactorFamily):
    """Test-scoped next-period returns expression family."""

    @staticmethod
    def factor_expr():
        from tools.data.types import DataColumn
        from tools.parameters import DataColumnParam, WindowParam, TypeParam

        SC = DataColumnParam('SC', default_value=DataColumn.CLOSE_ADJUSTED)
        RF = WindowParam('RF')
        S = TypeParam('S', default_value=1, typ=int)
        return (SC.delta(RF) / SC.shift(RF)).shift(-RF).shift(S - 1)
