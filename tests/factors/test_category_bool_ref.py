from __future__ import annotations

import pandas as pd
import pytest

from tools.data.types import DataFreq, UniqueNameObject
from alpha.factor import CategoryBoolRef
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.inputs.timeline import build_panel_timeline
from tools.products.categories.Category import Category


class _Product(UniqueNameObject):
    pass


def _timeline(products: list[_Product]):
    frame = pd.DataFrame(
        {"CLOSE": [1.0, 2.0]},
        index=pd.to_datetime(["2025-01-02 09:00", "2025-01-02 09:01"]),
    )
    return build_panel_timeline(
        products,
        DataFreq.MIN1,
        {(product, "MIN1"): frame for product in products},
    )


def test_category_from_members_exposes_boolean_factor_expr_leaves():
    copper = _Product(name="CU.SHF")
    soybean = _Product(name="M.DCE")
    sector = Category.from_members(
        alias="ResearchSector",
        type=_Product,
        labels={"metal": ["CU.SHF"]},
    )

    result = sector["metal"].evaluate(
        ctx=EvaluateContext(
            products=[copper, soybean],
            freq=DataFreq.MIN1,
            cache={},
            panel_timeline=_timeline([copper, soybean]),
        )
    )

    expected = pd.DataFrame(
        {copper: [True, True], soybean: [False, False]},
        index=result.index,
        dtype=bool,
    )
    pd.testing.assert_frame_equal(result, expected)
    assert sector["Others"].evaluate(
        ctx=EvaluateContext(
            products=[copper, soybean],
            freq=DataFreq.MIN1,
            cache={},
            panel_timeline=_timeline([copper, soybean]),
        )
    ).iloc[0].to_dict() == {copper: False, soybean: True}


def test_category_from_members_rejects_overlaps_and_explicit_others():
    with pytest.raises(ValueError, match="both 'metal' and 'agri'"):
        Category.from_members(
            alias="OverlappingResearchSector",
            type=_Product,
            labels={"metal": ["CU.SHF"], "agri": ["CU.SHF"]},
        )
    with pytest.raises(ValueError, match="derived automatically"):
        Category.from_members(
            alias="ExplicitOthersResearchSector",
            type=_Product,
            labels={"Others": ["M.DCE"]},
        )


def test_category_label_selection_returns_category_boolean_factor_expr_leaf():
    sector = Category.from_members(
        alias="LeafResearchSector",
        type=_Product,
        labels={"metal": ["CU.SHF"]},
    )

    assert isinstance(sector["metal"], CategoryBoolRef)
    assert sector["metal"]._get_alias() == "CAT_LeafResearchSector_metal"


def test_category_membership_uses_alpha_rust_plan_without_legacy_builder(monkeypatch):
    copper = _Product(name="CU.SHF")
    soybean = _Product(name="M.DCE")
    sector = Category.from_members(
        alias="RustResearchSector",
        type=_Product,
        labels={"metal": ["CU.SHF"]},
    )
    expression = sector["metal"]

    from tools.factors.adapters.alpha.planning import batch as rust_plan

    def reject_legacy_builder(*_args, **_kwargs):
        raise AssertionError("category membership entered the legacy matrix builder")

    monkeypatch.setattr(rust_plan, "_PlanBuilder", reject_legacy_builder, raising=False)
    context = EvaluateContext(
        products=[copper, soybean],
        freq=DataFreq.MIN1,
        cache={},
        panel_timeline=_timeline([copper, soybean]),
    )
    from alpha.factor.category import CategoryBoolRef as AlphaCategoryBoolRef
    from tools.factors.adapters.alpha.planning import (
        alpha_batch_plan_eligible,
        lower_alpha_host_expression,
    )

    lowered = lower_alpha_host_expression(expression, context)
    assert isinstance(lowered, AlphaCategoryBoolRef)
    assert alpha_batch_plan_eligible(lowered)
    result = expression.evaluate(
        ctx=context,
    )

    assert result.iloc[0].to_dict() == {copper: True, soybean: False}
