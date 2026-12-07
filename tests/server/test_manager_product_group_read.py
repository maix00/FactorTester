from types import SimpleNamespace

from server.manager.http import catalog_routes
from server.manager.services.client_product_catalog import ClientProductCatalogMixin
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


def test_product_group_revision_routes_are_owner_scoped_and_decoded(monkeypatch):
    responses = []
    calls = []

    class ClientState:
        def product_group_revision_page(self, principal, group_ref, *, offset, limit):
            calls.append(("page", principal, group_ref, offset, limit))
            return {
                "revisions": [{"revision_ref": "product-group-revision:r1"}],
                "offset": offset,
                "limit": limit,
                "has_more": False,
            }

        def product_group_revision(self, principal, group_ref, revision_ref):
            calls.append(("detail", principal, group_ref, revision_ref))
            return {
                "revision_manifest": {"revision_ref": revision_ref},
                "object_definition": {"name": "Rates"},
            }

    class Handler(catalog_routes.CatalogRoutesMixin):
        state = SimpleNamespace(client_state=ClientState())

        def _session(self):
            return {"username": "alice"}

        def _visitor_mode(self):
            return None

    monkeypatch.setattr(
        catalog_routes, "json_response",
        lambda _handler, value, status=200: responses.append((value, status)),
    )
    handler = Handler()
    assert handler._serve_product_catalog(SimpleNamespace(
        path="/api/product-library/product-groups/product-group%3Arates/revisions",
        query="offset=20&limit=10",
    )) is True
    assert handler._serve_product_catalog(SimpleNamespace(
        path=("/api/product-library/product-groups/product-group%3Arates/revisions/"
              "product-group-revision%3Ar1"),
        query="",
    )) is True

    assert calls == [
        ("page", "alice", "product-group:rates", 20, 10),
        ("detail", "alice", "product-group:rates", "product-group-revision:r1"),
    ]
    assert responses[0][0]["revisions"][0]["revision_ref"] == "product-group-revision:r1"
    assert responses[1][0]["object_definition"]["name"] == "Rates"


def test_revision_reads_resolve_owned_definition_without_expanding_catalog():
    calls = []

    class RevisionStore:
        def revision_entities_for_object(self, **kwargs):
            calls.append(("page", kwargs))
            return []

        def get_entity(self, *_args):
            return None

    class ClientState(ClientProductCatalogMixin):
        account_domain_sync = SimpleNamespace(local=RevisionStore())

        def _authoritative_product_groups(self, principal):
            calls.append(("groups", principal))
            return ([{"id": "rates", "name": "Rates"}] if principal == "alice" else [])

        def product_records(self, *_args):
            raise AssertionError("revision reads must not expand the product catalog")

        def product_records_for_paths(self, *_args, **_kwargs):
            raise AssertionError("revision reads must not expand the product catalog")

    client = ClientState()
    assert client.product_group_revision_page(
        "alice", "product-group:rates", limit=20,
    )["revisions"] == []
    assert client.product_group_revision_page("bob", "product-group:rates") is None
    assert client.product_group_revision(
        "bob", "product-group:rates", "product-group-revision:r1",
    ) is None
    assert calls == [
        ("groups", "alice"),
        ("page", {
            "principal": "alice",
            "object_ref": "product-group:rates",
            "object_kind": "product_group",
            "offset": 0,
            "limit": 21,
        }),
        ("groups", "bob"),
        ("groups", "bob"),
    ]
