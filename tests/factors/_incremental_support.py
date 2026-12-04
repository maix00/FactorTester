"""Shared panel fixtures for Alpha batch/incremental parity tests."""

import pandas as pd

from tools.data.types import DataColumn, DataFreq
from tools.factors.adapters.alpha.expression import EvaluateContext
from tools.factors.adapters.alpha.inputs.timeline import build_panel_timeline


def panel() -> tuple[tuple[str, ...], pd.DataFrame]:
    products = ("P1", "P2", "P3")
    index = pd.date_range("2024-01-01 09:00", periods=5, freq="min")
    rows = pd.DataFrame(
        {
            ("P1", DataColumn.CLOSE.name): [10.0, 11.0, 12.0, 13.0, 14.0],
            ("P2", DataColumn.CLOSE.name): [20.0, 18.0, 16.0, 14.0, 12.0],
            ("P3", DataColumn.CLOSE.name): [30.0, 30.0, 31.0, 32.0, 35.0],
            ("P1", DataColumn.OPEN.name): [9.0, 10.0, 10.0, 11.0, 13.0],
            ("P2", DataColumn.OPEN.name): [19.0, 17.0, 17.0, 13.0, 11.0],
            ("P3", DataColumn.OPEN.name): [29.0, 29.0, 30.0, 33.0, 36.0],
        },
        index=index,
    )
    rows.columns = pd.MultiIndex.from_tuples(rows.columns)
    return products, rows


def batch_eval(expr, products: tuple[str, ...], rows: pd.DataFrame) -> pd.DataFrame:
    preloaded = {
        (product, DataFreq.MIN1.name): rows[product]
        for product in products
    }
    return expr.evaluate(
        ctx=EvaluateContext(
            products=products,
            freq=DataFreq.MIN1,
            cache={},
            preloaded=preloaded,
            panel_timeline=build_panel_timeline(products, DataFreq.MIN1, preloaded),
        )
    )


def live_eval(expr, products: tuple[str, ...], rows: pd.DataFrame) -> pd.DataFrame:
    executor = expr.compile_incremental(
        factor_alias="factor",
        products=products,
        source_freq=DataFreq.MIN1,
    )
    observed = []
    for timestamp, row in rows.iterrows():
        fields = {
            product: {
                column: row[(product, column)]
                for column in rows[product].columns
            }
            for product in products
        }
        executor.on_bar(timestamp, fields)
        observed.append(pd.Series(executor.on_signal(timestamp), name=timestamp))
    return pd.DataFrame(observed, index=rows.index)[list(products)]
