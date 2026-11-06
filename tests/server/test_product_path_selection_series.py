from tools.products.Futures import Futures
from tools.products.Product import Product
from tools.products.classifier_paths import classifier_object_path
from tools.products.series import ProductSeriesRef
from server.modules.products.product_path_selection import resolve_selection_products


def test_parent_product_and_continuous_series_are_separate_selectable_paths():
    from server.modules.shared.price_services import cached_product_tree, cached_products

    parent = cached_products()[0]
    series = ProductSeriesRef(
        parent, "primary_raw", "主序列 · 原始", parent.name,
        selectable_product=True, source_member_id="LocalCNFuturesMIN1",
    )
    tree = {
        Product: {
            "$SUBCLASS$": {
                Futures: {
                    "$SUBCLASS$": {
                        "CNFutures": {"$OBJECTS$": [parent]},
                        "ContinuousSeries": {"$OBJECTS$": [series]},
                    },
                },
            },
        },
    }
    parent_path = classifier_object_path(parent)
    series_path = classifier_object_path(series)

    paths, products = resolve_selection_products(
        [parent_path, series_path], tree,
    )

    assert paths == [parent_path, series_path]
    assert {classifier_object_path(product) for product in products} == {
        parent_path, series_path,
    }


def test_real_tree_path_selection_keeps_one_series_distinct_from_its_parent():
    from server.modules.shared.price_services import cached_product_tree, cached_products

    parent = next(
        product for product in cached_products() if product.name == "SI.GFE"
    )
    series = next(
        item for item in parent.get_series_variants() if item.selectable_product
    )
    parent_path = classifier_object_path(parent)
    series_path = classifier_object_path(series)

    paths, selected = resolve_selection_products(
        [series_path], cached_product_tree().tree,
    )

    assert paths == [series_path]
    assert [classifier_object_path(item) for item in selected] == [series_path]
    assert series_path != parent_path
