from pathlib import Path

from sources.LocalCNFutures import CNFutures as cn_module
from tools.products.Futures import Futures
from tools.products.Product import Product


def test_product_and_futures_expose_typed_primary_variants():
    product = Product("SERIES.PLAIN", _local_only=True)
    future = Futures("SERIES.FUT", _local_only=True)

    assert [item.variant for item in product.get_series_variants()] == ["primary_raw"]
    assert [item.variant for item in future.get_series_variants()] == [
        "primary_raw",
        "primary_adjusted",
    ]


def test_local_cn_futures_adds_secondary_variants_only_when_data_exists(monkeypatch, tmp_path: Path):
    minute = tmp_path / "main_mink"
    daily = tmp_path / "main_dayk"
    minute.mkdir()
    daily.mkdir()
    (minute / "SERIES_S.DCE.parquet").touch()
    monkeypatch.setattr(cn_module, "data_dir_min", str(minute))
    monkeypatch.setattr(cn_module, "data_dir_day", str(daily))
    future = cn_module.CNFutures("SERIES.DCE")

    refs = future.get_series_variants()

    assert [item.variant for item in refs] == [
        "primary_raw",
        "primary_adjusted",
        "secondary_raw",
        "secondary_adjusted",
        "secondary_causal_back_adjusted",
    ]
    assert all(ref.backing_product_name == "SERIES_S.DCE" for ref in refs[2:])
    assert all(ref.selectable_product for ref in refs[2:])
