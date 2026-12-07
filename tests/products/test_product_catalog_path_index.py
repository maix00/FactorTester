from server.services import product_catalog_projection as projection


def test_selected_product_path_lookup_is_source_scoped_and_deduplicated(monkeypatch, request):
    rows = (
        {
            "name": "A",
            "product_path": "Product/A",
            "source_ids": ["bundle-a", "bundle-shared"],
        },
        {
            "name": "B",
            "product_path": "Product/B",
            "source_ids": ["bundle-a"],
        },
        {
            "name": "C",
            "product_path": "Product/C",
            "source_ids": ["bundle-b"],
        },
    )
    monkeypatch.setattr(projection, "catalog_product_records", lambda: rows)
    monkeypatch.setattr(
        projection, "normalize_source_ids", lambda source_ids: tuple(source_ids or ()),
    )
    projection.catalog_product_path_keys.cache_clear()
    request.addfinalizer(projection.catalog_product_path_keys.cache_clear)

    selected = projection.product_records_for_paths(
        ["Product/C", "Product/A", "Product/A", "Product/missing"],
        source_ids=["bundle-shared"],
    )

    assert [row["name"] for row in selected] == ["A"]
    assert selected[0] is rows[0]
