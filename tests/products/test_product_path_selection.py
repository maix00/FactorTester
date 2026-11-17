from __future__ import annotations

from server.modules.products.product_path_selection import (
    canonicalize_selection_paths,
    resolve_selection_products,
)


class _Product:
    def __init__(self, name):
        self.name = name


def test_negative_product_path_excludes_leaf_while_parent_path_is_retained():
    rb = _Product("RB.SHF")
    hc = _Product("HC.SHF")
    tree = {"Metals": {"$OBJECTS$": [rb, hc]}}

    paths, products = resolve_selection_products(
        ["Metals", "-Metals/_products/RB.SHF"],
        tree,
    )

    assert paths == ["Metals", "-Metals/_products/RB.SHF"]
    assert [product.name for product in products] == ["HC.SHF"]


def test_duplicate_or_redundant_selection_paths_are_canonicalized():
    paths = canonicalize_selection_paths([
        "Metals",
        "Metals/_products/RB.SHF",
        "-Metals/_products/RB.SHF",
        "-Metals/_products/RB.SHF",
    ])

    assert paths == ["Metals", "-Metals/_products/RB.SHF"]
