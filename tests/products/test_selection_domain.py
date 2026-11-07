from __future__ import annotations

from tools.products import product_path_selection


class _Product:
    name = "RB.SHF"


def test_selection_domain_keeps_path_resolution_injected_and_has_no_tester_adapter(monkeypatch) -> None:
    product = _Product()
    monkeypatch.setattr(
        product_path_selection,
        "_product_resolver",
        lambda paths: (list(paths), [product]),
    )

    selection = product_path_selection.ProductPathSelection.from_paths(
        "rates",
        ["Futures/CN/_products/RB.SHF"],
        label="Rates",
    )

    assert selection.products == [product]
    assert selection.to_submission_dict()["selected_paths"] == [
        "Futures/CN/_products/RB.SHF",
    ]
    assert not hasattr(product_path_selection.ProductPathSelection, "from_tester")
