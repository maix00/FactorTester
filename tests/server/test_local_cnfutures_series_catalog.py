from sources.LocalCNFutures import CNFutures as local_cnfutures


def test_series_file_inventory_scans_once_per_directory_revision(monkeypatch, tmp_path):
    local_cnfutures._series_parquet_stems.cache_clear()
    first = tmp_path / "A.parquet"
    first.touch()

    calls = 0
    original_scandir = local_cnfutures.os.scandir

    def count_scandir(path):
        nonlocal calls
        if str(path) == str(tmp_path):
            calls += 1
        return original_scandir(path)

    monkeypatch.setattr(local_cnfutures.os, "scandir", count_scandir)
    try:
        assert local_cnfutures._has_series_parquet(str(tmp_path), "A")
        assert not local_cnfutures._has_series_parquet(str(tmp_path), "MISSING")
        assert calls == 1

        (tmp_path / "B.parquet").touch()
        assert local_cnfutures._has_series_parquet(str(tmp_path), "B")
        assert calls == 2
    finally:
        local_cnfutures._series_parquet_stems.cache_clear()


def test_registered_series_names_distinguish_roll_adjustment_basis():
    from server.modules.shared.price_services import cached_products

    product = next(item for item in cached_products() if item.name == "T.CFE")
    labels = {
        item.variant: item.label
        for item in product.get_series_variants()
        if item.selectable_product
    }

    assert labels["primary_raw"] == "主连 · 原始"
    assert labels["primary_adjusted"] == "主连 · 前复权"
    assert labels["primary_causal_back_adjusted"] == "主连 · 因果后复权"
    assert labels["secondary_raw"] == "次主连 · 原始"
    assert labels["secondary_adjusted"] == "次主连 · 前复权"
    assert labels["secondary_causal_back_adjusted"] == "次主连 · 因果后复权"
