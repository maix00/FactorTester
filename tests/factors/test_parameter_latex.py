"""Symbolic parameters must remain literal inside generated math."""
import re

from tools.factors.Parameters import FactorFreqParam
from tools.factors.adapters.alpha.refs import ColumnRef, ParamRef
from tools.factors.adapters.alpha.signal_align import SignalAlign
from tools.data.types import DataColumn


def test_frequency_parameter_in_shift_is_escaped_everywhere():
    expr = ColumnRef(DataColumn.OPEN_ADJUSTED).shift(FactorFreqParam)
    latex = SignalAlign(expr, '$F').to_latex()
    assert latex.count(r'\textcolor{red}{\$F}') == 2
    assert not re.search(r'(?<!\\)\$', latex)
    assert FactorFreqParam.alias == '$F'


def test_term_structure_column_parameter_uses_same_literal_label():
    from tools.factors.adapters.alpha.authoring import term_spread
    expr = term_spread(column=FactorFreqParam)
    assert r'\textcolor{red}{\$F}' in expr.to_latex()


def test_bound_column_parameter_remains_an_indexed_series():
    from tools.parameters import DataColumnParam
    parameter=DataColumnParam('LatexColumn',DataColumn.CLOSE)
    result=ParamRef(parameter).to_latex(values={'LatexColumn':DataColumn.OPEN})
    assert result == 'O_t'
    assert 'DataColumn.' not in result
