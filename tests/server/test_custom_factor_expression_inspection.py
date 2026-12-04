from server.modules.custom_factors.presentation.expression_facts import (
    fixed_column_refs,
)
from alpha.factor import ColumnRef, FactorParam, ParamRef
from tools.data.types import DataColumn


def test_fixed_column_refs_preserve_first_expression_appearance() -> None:
    close = ColumnRef(DataColumn.CLOSE_ADJUSTED)
    high = ColumnRef(DataColumn.HIGH_ADJUSTED)
    low = ColumnRef(DataColumn.LOW_ADJUSTED)
    expr = (close * 2 - high - low) / (high - low + 1e-10)

    assert fixed_column_refs(expr) == ["CA", "HA", "LA"]


def test_fixed_column_refs_do_not_report_parameter_references() -> None:
    price = FactorParam("P", default_value="CA")
    high = ColumnRef(DataColumn.HIGH_ADJUSTED)
    low = ColumnRef(DataColumn.LOW_ADJUSTED)
    expr = (ParamRef(price) - high - low) / (high - low + 1e-10)

    assert fixed_column_refs(expr) == ["HA", "LA"]
