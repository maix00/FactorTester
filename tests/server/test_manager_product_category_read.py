from types import SimpleNamespace

from server.manager.http import catalog_routes
from server.modules.products import product_candidate_scope


def test_visitor_category_filter_only_narrows_public_product_rows(monkeypatch):
    responses = []
    rows = [
        {"name": "PUBLIC", "product_path": "Product/Public", "source_ids": ["public-bundle"]},
        {"name": "INTERNAL", "product_path": "Product/Internal", "source_ids": ["internal-bundle"]},
    ]

    class ClientState:
        def product_names(self):
            return rows

    class State:
        client_state = ClientState()
        server_id = "manager-public"

        def federated_source_descriptors(self):
            return [{"id": "public-bundle"}, {"id": "internal-bundle"}]

    class Visitor:
        principal = "__public_jobs__:visitor-id"

    class Handler(catalog_routes.CatalogRoutesMixin):
        state = State()

        def _session(self):
            return None

        def _visitor_mode(self):
            return Visitor()

    def public_descriptors(descriptors, *, local_server_id):
        assert local_server_id == "manager-public"
        return [
            {**row, "visitor_data_accessible": row["id"] == "public-bundle"}
            for row in descriptors
        ]

    def filter_public_products(products, source_ids):
        assert source_ids == ("public-bundle",)
        return [row for row in products if row["source_ids"] == ["public-bundle"]]

    def constrain_public_products(products, *, username, category_ids):
        assert username == Visitor.principal
        assert category_ids == ["public-category"]
        assert [row["name"] for row in products] == ["PUBLIC"]
        return products

    monkeypatch.setattr(catalog_routes, "visitor_source_descriptors", public_descriptors)
    monkeypatch.setattr(catalog_routes, "select_visitor_source_ids", lambda query, descriptors: ("public-bundle",))
    monkeypatch.setattr(catalog_routes, "filter_product_rows", filter_public_products)
    monkeypatch.setattr(product_candidate_scope, "constrain_product_records", constrain_public_products)
    monkeypatch.setattr(
        catalog_routes, "json_response",
        lambda _handler, value, status=200: responses.append((value, status)),
    )

    handled = Handler()._serve_product_catalog(SimpleNamespace(
        path="/api/product-library/products",
        query="category_id=public-category&page=1&limit=25",
    ))

    assert handled is True
    assert responses[0][1] == 200
    assert responses[0][0]["total"] == 1
    assert [row["name"] for row in responses[0][0]["products"]] == ["PUBLIC"]
