from __future__ import annotations

import pandas as pd

from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.authoring import ColumnRef
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.products.categories.Category import Category
def test_alpha_rust_group_transforms_match_batch_values() -> None:
    products = ("P1", "P2", "P3", "P4")
    index = pd.date_range("2024-01-01 09:00", periods=3, freq="min")
    rows = pd.DataFrame(
        {
            (product, DataColumn.CLOSE.name): values
            for product, values in {
                "P1": [1.0, 4.0, 7.0],
                "P2": [3.0, 2.0, 8.0],
                "P3": [10.0, 9.0, 5.0],
                "P4": [12.0, 6.0, 6.0],
            }.items()
        },
        index=index,
    )
    rows[[(product, DataColumn.OPEN.name) for product in products]] = 1.0
    rows.loc[index[1], ("P2", DataColumn.OPEN.name)] = 0.0
    rows.columns = pd.MultiIndex.from_tuples(rows.columns)
    category = Category.from_members(
        alias="IncrementalGroupKernel",
        type=str,
        labels={"first": ["P1", "P2"], "second": ["P3", "P4"]},
    )
    close = ColumnRef(DataColumn.CLOSE)
    mask = ColumnRef(DataColumn.OPEN) > 0.0
    preloaded = {
        (product, DataFreq.MIN1.name): rows[product]
        for product in products
    }
    for method in ("cs_group_rank", "cs_group_zscore", "cs_group_demean"):
        expression = getattr(close, method)(category, mask=mask)
        batch = expression.evaluate(
            ctx=EvaluateContext(
                products=products,
                freq=DataFreq.MIN1,
                cache={},
                preloaded=preloaded,
            )
        )
        executor = expression.compile_incremental(
            factor_alias=f"group_{method}",
            products=products,
            source_freq=DataFreq.MIN1,
        )
        live_rows = []
        for timestamp, row in rows.iterrows():
            executor.on_bar(
                timestamp,
                {
                    product: {
                        DataColumn.CLOSE.name: row[(product, DataColumn.CLOSE.name)],
                        DataColumn.OPEN.name: row[(product, DataColumn.OPEN.name)],
                    }
                    for product in products
                },
            )
            live_rows.append(pd.Series(executor.on_signal(timestamp), name=timestamp))
        live = pd.DataFrame(live_rows, index=index)[list(products)]
        pd.testing.assert_frame_equal(live, batch.loc[:, list(products)])
