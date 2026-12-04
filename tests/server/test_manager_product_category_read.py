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
        def product_records_for_paths(self, product_paths, *, source_ids):
            assert set(product_paths) == {"Product/Public"}
            assert source_ids == ("public-bundle",)
            return [rows[0]]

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

    def resolve_public_products(*, username, category_ids, group_refs, product_paths):
        assert username == Visitor.principal
        assert category_ids == ["public-category"]
        assert group_refs == []
        assert product_paths == []
        return {"Product/Public"}

    monkeypatch.setattr(catalog_routes, "visitor_source_descriptors", public_descriptors)
    monkeypatch.setattr(catalog_routes, "select_visitor_source_ids", lambda query, descriptors: ("public-bundle",))
    monkeypatch.setattr(product_candidate_scope, "resolve_product_record_paths", resolve_public_products)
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


def test_visitor_group_filter_only_narrows_public_product_rows(monkeypatch):
    responses = []
    rows = [
        {"name": "PUBLIC", "product_path": "Product/Public", "source_ids": ["public-bundle"]},
        {"name": "INTERNAL", "product_path": "Product/Internal", "source_ids": ["internal-bundle"]},
    ]

    class ClientState:
        def product_records_for_paths(self, product_paths, *, source_ids):
            assert set(product_paths) == {"Product/Public"}
            assert source_ids == ("public-bundle",)
            return [rows[0]]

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

    def resolve_public_products(*, username, category_ids, group_refs, product_paths):
        assert username == Visitor.principal
        assert category_ids == []
        assert group_refs == ["product-group:visitor-group"]
        assert product_paths == []
        return {"Product/Public"}

    monkeypatch.setattr(catalog_routes, "visitor_source_descriptors", public_descriptors)
    monkeypatch.setattr(catalog_routes, "select_visitor_source_ids", lambda query, descriptors: ("public-bundle",))
    monkeypatch.setattr(product_candidate_scope, "resolve_product_record_paths", resolve_public_products)
    monkeypatch.setattr(
        catalog_routes, "json_response",
        lambda _handler, value, status=200: responses.append((value, status)),
    )

    handled = Handler()._serve_product_catalog(SimpleNamespace(
        path="/api/product-library/products",
        query="group_ref=product-group%3Avisitor-group&page=1&limit=25",
    ))

    assert handled is True
    assert responses[0][1] == 200
    assert responses[0][0]["total"] == 1
    assert [row["name"] for row in responses[0][0]["products"]] == ["PUBLIC"]
