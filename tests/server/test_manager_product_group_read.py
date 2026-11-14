from types import SimpleNamespace

from server.manager.http import catalog_routes
from server.modules.products import product_candidate_scope


def test_group_member_query_reuses_group_scope_and_server_pagination(monkeypatch):
    responses = []
    source_rows = [
        {
            "name": f"P{index:03d}",
            "product_path": f"Product/Futures/_products/P{index:03d}",
            "source_ids": ["bundle-a", "bundle-b"] if index == 0 else ["bundle-a"],
        }
        for index in range(60)
    ]

    class ClientState:
        def product_records_for_paths(self, product_paths, *, source_ids):
            assert source_ids == ("bundle-a",)
            return [
                row for row in source_rows
                if row["product_path"] in set(product_paths)
                and "bundle-a" in row["source_ids"]
            ]

    class State:
        client_state = ClientState()

    class Handler(catalog_routes.CatalogRoutesMixin):
        state = State()

        def _session(self):
            return {"username": "alice"}

        def _visitor_mode(self):
            return None

    def group_scope(*, username, category_ids, group_refs, product_paths):
        assert username == "alice"
        assert category_ids == []
        assert group_refs == ["product-group:pg_rates"]
        assert product_paths == []
        return {
            f"Product/Futures/_products/P{index:03d}"
            for index in range(0, 60, 2)
        }

    monkeypatch.setattr(catalog_routes, "product_library_source_ids", lambda _query: ("bundle-a",))
    monkeypatch.setattr(product_candidate_scope, "resolve_product_record_paths", group_scope)
    monkeypatch.setattr(
        catalog_routes, "json_response",
        lambda _handler, value, status=200: responses.append((value, status)),
    )

    handled = Handler()._serve_product_catalog(SimpleNamespace(
        path="/api/product-library/products",
        query="group_ref=product-group%3Apg_rates&page=2&limit=25",
    ))

    assert handled is True
    payload, status = responses[0]
    assert status == 200
    assert payload["total"] == 30
    assert payload["page"] == 2
    assert payload["limit"] == 25
    assert [row["name"] for row in payload["products"]] == [
        "P050", "P052", "P054", "P056", "P058",
    ]
