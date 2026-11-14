from __future__ import annotations

import pandas as pd
import pytest

from tools.data.types import DataColumn, DataFreq, UniqueNameObject
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.refs import ColumnRef
from tools.products.categories.Category import Category


class _Product(UniqueNameObject):
    pass


def _ctx(products, values, *, masks=None, exposures=None):
    preloaded = {}
    for product in products:
        columns = {DataColumn.CLOSE.name: [values[product]]}
        if masks is not None:
            columns[DataColumn.OPEN.name] = [float(masks[product])]
        if exposures is not None:
            columns[DataColumn.HIGH.name] = [exposures[product]]
        preloaded[(product, DataFreq.MIN1.name)] = pd.DataFrame(columns)
    return EvaluateContext(
        products=products, freq=DataFreq.MIN1, preloaded=preloaded, cache={},
    )


@pytest.fixture(autouse=True)
def _require_alpha_plan(monkeypatch):
    def reject_legacy_builder(*args, **kwargs):
        pytest.fail("cross-sectional feature used the legacy matrix planner")

    monkeypatch.setattr(
        "tools.factors.adapters.alpha.planning.batch._PlanBuilder",
        reject_legacy_builder, raising=False)


def test_cs_group_rank_ranks_each_category_independently():
    copper = _Product(name="CU.SHF")
    aluminum = _Product(name="AL.SHF")
    soybean = _Product(name="M.DCE")
    palm = _Product(name="P.DCE")
    sector = Category.from_members(
        alias="GroupRankSector",
        type=_Product,
        labels={
            "metal": [copper, aluminum],
            "agri": [soybean, palm],
        },
    )
    values = {copper: 1.0, aluminum: 3.0, soybean: 100.0, palm: 200.0}

    products = [copper, aluminum, soybean, palm]
    result = ColumnRef(DataColumn.CLOSE).cs_group_rank(sector).evaluate(
        ctx=_ctx(products, values),
    )

    expected = pd.DataFrame({copper: [0.0], aluminum: [0.5], soybean: [0.0], palm: [0.5]})
    pd.testing.assert_frame_equal(result, expected)


def test_cs_group_zscore_and_demean_respect_category_membership_and_mask():
    left, right, excluded = (_Product(name=name) for name in ("A", "B", "C"))
    category = Category.from_members(
        alias="GroupNormalizeSector", type=_Product,
        labels={"included": [left, right], "other": [excluded]},
    )
    products = [left, right, excluded]
    values = {left: 1.0, right: 3.0, excluded: 100.0}
    mask = {left: True, right: True, excluded: False}

    zscore = ColumnRef(DataColumn.CLOSE).cs_group_zscore(
        category, mask=ColumnRef(DataColumn.OPEN) > 0,
    ).evaluate(
        ctx=_ctx(products, values, masks=mask),
    )
    demean = ColumnRef(DataColumn.CLOSE).cs_group_demean(
        category, mask=ColumnRef(DataColumn.OPEN) > 0,
    ).evaluate(
        ctx=_ctx(products, values, masks=mask),
    )

    assert zscore.iloc[0, 0] == pytest.approx(-0.7071067811865475)
    assert zscore.iloc[0, 1] == pytest.approx(0.7071067811865475)
    assert pd.isna(zscore.iloc[0, 2])
    assert demean.iloc[0, 0] == -1.0
    assert demean.iloc[0, 1] == 1.0
    assert pd.isna(demean.iloc[0, 2])


def test_cs_residualize_returns_cross_sectional_ols_residuals():
    products = [_Product(name=name) for name in ("A", "B", "C")]
    exposure = {products[0]: 1.0, products[1]: 2.0, products[2]: 3.0}
    signal = {products[0]: 3.0, products[1]: 5.0, products[2]: 8.0}

    result = ColumnRef(DataColumn.CLOSE).cs_residualize(
        ColumnRef(DataColumn.HIGH),
    ).evaluate(
        ctx=_ctx(products, signal, exposures=exposure),
    )

    assert result.iloc[0, 0] == pytest.approx(1 / 6)
    assert result.iloc[0, 1] == pytest.approx(-1 / 3)
    assert result.iloc[0, 2] == pytest.approx(1 / 6)
