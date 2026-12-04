"""Small, deterministic MAIN input; never read or overwrite a user's workbook."""
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from openpyxl import Workbook

from tools.data.types import DataFreq


@pytest.fixture
def synthetic_main_workbook(tmp_path):
    times = pd.DatetimeIndex(np.concatenate([
        pd.date_range(day + pd.Timedelta(hours=9), periods=345, freq="min").values
        for day in pd.date_range("2025-01-06", periods=4, freq="B")
    ]))
    prices = 100 + np.arange(len(times)) * .01 + np.sin(np.arange(len(times)) / 7)
    frame = pd.DataFrame({"OPEN": prices, "CLOSE": prices}, index=pd.MultiIndex.from_arrays(
        [times.normalize(), times], names=["DAY1", "MIN1"],
    ))

    class View:
        day_periods = 345

        def __init__(self, name):
            self.data = frame if name == "A.DCE" else frame * .9 + 20 + np.cos(np.arange(len(times))[:, None] / 11)

        def get_and_adjust_cols(self, columns, **kwargs):
            return self.data[columns]

        def get_current_source(self):
            return source

        def _resource_id_for_source(self, source):
            return "synthetic-main:A:MIN1"

    class Product:
        def __init__(self, name="A.DCE"):
            self.name = name
            self.code = name.split(".")[0]
            self.MIN1 = View(name)

        def list_available_freqs(self):
            return [DataFreq.MIN1]

    product = Product()
    class Source:
        key = "synthetic-main"

        def read_adjustment_rolls(self, products, **kwargs):
            return {p: [] for p in products}

    source = Source()
    # Concrete cached values, as read after spreadsheet calculation. No roll
    # occurs in this fixture; roll semantics are covered by separate real data.
    path = tmp_path / "input" / "A.xlsx"
    path.parent.mkdir()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "MAIN"
    sheet.append(["deterministic synthetic cached MAIN"])
    headers = [f"field_{i}" for i in range(22)]
    for i, name in [(0, "trading_day"), (1, "trade_time"), (6, "open_price"), (21, "adjustment_mul")]:
        headers[i] = name
    sheet.append(headers)
    for timestamp, price in zip(times, prices, strict=True):
        row = [None] * 22
        row[0], row[1], row[6], row[21] = timestamp.normalize().to_pydatetime(), timestamp.to_pydatetime(), float(price), 1.
        sheet.append(row)
    workbook.save(path)
    workbook.close()
    return SimpleNamespace(path=path, times=times, prices=prices, product=product, make_product=Product, rows=len(times))
