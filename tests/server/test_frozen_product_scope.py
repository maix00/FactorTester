import hashlib
import json
import pytest


@pytest.fixture(autouse=True)
def isolate_product_resolver(monkeypatch):
    # These tests exercise shared configuration wiring with synthetic Product/A
    # paths. Actual category expansion and drift are tested in products/.
    monkeypatch.setattr(
        "server.modules.products.product_category_paths.resolve_product_scope_paths",
        lambda paths, **_: sorted(set(paths)),
    )


def scope_metadata(paths):
    return {"definition_paths": paths,
            "resolution_sha256": hashlib.sha256(json.dumps(
                sorted(set(paths)), ensure_ascii=False, separators=(",", ":"),
            ).encode()).hexdigest()}


from server.modules.research.research_jobs import _execution_payload
from server.modules.shared.run_spec_resolution.products import selection_from_request
from server.services.frozen_product_scope import freeze_product_scope
from server.services.nautilus_bridge.catalog_plan import catalog_staging_requests


def test_strategy_bindings_share_one_frozen_catalog_scope() -> None:
    path = "Futures/Treasury/_products/T.CFE"
    requests = catalog_staging_requests({"configuration": {
        "shared": {"product_selections": {"scope-a": {"paths": [path]}}},
        "analyses": {"backtest": {
            "groups": [{"id": "parent", "product_path_selection_id": "scope-a"}],
            "factor_strategy_bindings": [
                {"strategy_id": "child", "product_group_ref": "scope-a"},
            ],
        }},
    }})

    assert requests == [
        {"scope_ref": "scope-a", "role": role, "paths": [path],
         "strategy_ids": ["child", "parent"]}
        for role in ("signal", "execution")
    ]


def test_freeze_product_scope_moves_reusable_objects_to_shared() -> None:
    configuration = {
        "payload": {
            "schema_version": 1,
            "shared": {
                "factor_families": [],
                "factors": [],
                "temporary_objects": {
                    "product_categories": {
                        "inline:session": {
                            "id": "inline:session",
                            "title_zh": "日夜盘",
                            "source_ids": ["LocalMIN1"],
                            "items": [{"label": "日盘", "paths": ["Product/A"]}],
                        }
                    },
                    "data_source_declarations": {
                        "LocalMIN1": {
                            "id": "LocalMIN1",
                            "frequency": "MIN1",
                            "mapping_revision": "sha256:mapping",
                        }
                    },
                },
            },
            "analyses": {
                "backtest": {
                    "groups": [{
                        "id": "group-a",
                        "product_path_selection_id": "inline:selection",
                    }],
                    "product_selections": {
                        "inline:selection": {
                            "product_path_selection_id": "inline:selection",
                            "label": "日盘组合",
                            "paths": ["Product/A"],
                            "selected_paths": ["Product/A"],
                            "category_ids": ["inline:session"],
                            "origin": "inline",
                        }
                    },
                }
            },
            "ui": {"backtest": {"product_path_candidates": [{"id": "catalog"}]}},
        }
    }

    frozen = freeze_product_scope(configuration, owner="alice", analyses=["backtest"])
    payload = frozen["payload"]

    assert payload["shared"]["product_selections"] == {
        "inline:selection": {
            **scope_metadata(["Product/A"]),
            "id": "inline:selection",
            "label": "日盘组合",
            "paths": ["Product/A"],
            "category_ids": ["inline:session"],
            "origin": "inline",
        }
    }
    assert payload["shared"]["product_categories"]["inline:session"]["items"] == [
        {"label": "日盘", "paths": ["Product/A"]}
    ]
    assert "data_source_declarations" not in payload["shared"]
    assert "product_selections" not in payload["analyses"]["backtest"]
    assert payload["analyses"]["backtest"]["groups"][0][
        "product_path_selection_id"
    ] == "inline:selection"
    assert "temporary_objects" not in payload["shared"]
    assert "product_path_candidates" not in payload["ui"]["backtest"]


def test_freeze_product_scope_accepts_assisted_group_reference_shape(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "server.modules.products.product_group_store."
        "load_authoritative_product_groups",
        lambda _owner: [{
            "id": "product-group:day", "name": "Day", "paths": ["Product/A"],
        }],
    )
    configuration = {
        "payload": {
            "shared": {"product_selections": {
                "product-group:day": {"paths": ["Product/A"]},
            }},
            "analyses": {"backtest": {"groups": [{
                "id": "group-a",
                "product_path_selection": {"group_ref": "product-group:day"},
            }]}},
            "ui": {},
        },
    }

    frozen = freeze_product_scope(
        configuration, owner="alice", analyses=["backtest"],
    )

    group = frozen["payload"]["analyses"]["backtest"]["groups"][0]
    assert group["product_path_selection_id"] == "product-group:day"
    assert group["product_path_selection"][
        "product_path_selection_id"
    ] == "product-group:day"
    assert group["product_path_selection"]["group_ref"] == "product-group:day"
    assert frozen["payload"]["shared"]["product_selections"][
        "product-group:day"
    ]["paths"] == ["Product/A"]


def test_embedded_product_scope_does_not_reopen_mutable_catalog(monkeypatch) -> None:
    configuration = {
        "payload": {
            "shared": {},
            "analyses": {"ic": {
                "product_path_selection_id": "frozen-a",
                "product_selections": {
                    "frozen-a": {"paths": ["Product/A"]},
                },
            }},
            "ui": {},
        },
    }
    monkeypatch.setattr(
        "server.services.frozen_product_scope._product_group_index",
        lambda _owner: (_ for _ in ()).throw(AssertionError("catalog reopened")),
    )

    frozen = freeze_product_scope(configuration, owner="alice", analyses=["ic"])

    assert frozen["payload"]["shared"]["product_selections"]["frozen-a"][
        "paths"
    ] == ["Product/A"]


def test_freeze_product_scope_consumes_react_inline_paths_from_test_inputs() -> None:
    selection_ref = "inline:factor-evaluation-scope"
    configuration = {
        "payload": {
            "shared": {
                "product_selections": {
                    selection_ref: {
                        "id": selection_ref,
                        "product_path_selection_id": selection_ref,
                        "paths": ["Product/A"],
                        "selected_paths": ["Product/A"],
                        "source_type": "manual_selection",
                        "source_key": selection_ref,
                    },
                },
            },
            "analyses": {
                "factor_evaluation": {
                    "product_path_selection_id": selection_ref,
                    "execution": {"settings": {
                        "product_path_selection_id": selection_ref,
                    }},
                },
            },
            "ui": {},
        },
    }

    frozen = freeze_product_scope(
        configuration,
        owner="alice",
        analyses=["factor_evaluation"],
        known_product_refs=frozenset({"Product/A"}),
    )

    payload = frozen["payload"]
    assert payload["shared"]["product_selections"][selection_ref]["paths"] == [
        "Product/A",
    ]
    assert payload["analyses"]["factor_evaluation"]["execution"]["settings"][
        "product_path_selection_id"
    ] == selection_ref
    # The root copy participates in freeze, then is compacted because the
    # runner's canonical field remains under execution.settings.
    assert "product_path_selection_id" not in payload["analyses"]["factor_evaluation"]


def test_catalog_product_group_is_resolved_authoritatively_by_owner(monkeypatch) -> None:
    configuration = {
        "payload": {
            "shared": {},
            "analyses": {"ic": {
                "product_path_selection_id": "product-group:pg-day",
                "product_selections": {
                    "product-group:pg-day": {
                        "product_path_selection_id": "product-group:pg-day",
                        "product_group_template_id": "product-group:pg-day",
                        "source_type": "user_product_group_template",
                        "paths": ["Product/StaleClientPath"],
                    },
                },
            }},
            "ui": {},
        },
    }
    monkeypatch.setattr(
        "server.services.frozen_product_scope._product_group_index",
        lambda owner: {
            "product-group:pg-day": {
                "id": "pg-day",
                "name": "CNFuturesDay",
                "paths": ["Product/Futures/CNFutures/_products/AP.CZC"],
                "category_ids": ["cnfutures_day_night"],
            },
        },
    )
    monkeypatch.setattr(
        "tools.data.sqlite.account_manager.product_group.current_product_group_revision_ref",
        lambda owner, group: "product-group-revision:pg-day-r1",
    )
    monkeypatch.setattr(
        "server.services.frozen_product_scope._freeze_categories",
        lambda **_kwargs: {},
    )

    frozen = freeze_product_scope(configuration, owner="alice", analyses=["ic"])

    selection = frozen["payload"]["shared"]["product_selections"][
        "product-group:pg-day"
    ]
    assert selection["paths"] == [
        "Product/Futures/CNFutures/_products/AP.CZC",
    ]
    assert selection["label"] == "CNFuturesDay"
    assert selection["origin"] == "catalog"
    assert selection["product_group_revision_ref"] == "product-group-revision:pg-day-r1"


def test_product_group_index_includes_authoritative_domain_mirror(
    monkeypatch,
) -> None:
    legacy = {
        "id": "pg-day",
        "name": "Stale legacy day group",
        "paths": ["Product/Stale"],
    }
    authoritative = {
        "id": "pg-day",
        "name": "CNFuturesDay",
        "paths": ["Product/Futures/CNFutures/_products/AP.CZC"],
    }
    monkeypatch.setattr(
        "server.modules.products.product_group_store.load_product_groups",
        lambda owner: [legacy],
    )

    class _Store:
        def __init__(self, path) -> None:
            pass

        def list_entities(self, **kwargs):
            return [{
                "entity_id": "pg-day",
                "payload": authoritative,
                "deleted": False,
            }]

    monkeypatch.setattr(
        "server.manager.storage.account_domain.local.LocalAccountDomainStore",
        _Store,
    )

    groups = __import__(
        "server.services.frozen_product_scope", fromlist=["_product_group_index"]
    )._product_group_index("alice")

    assert {key: groups["product-group:pg-day"][key] for key in authoritative} == authoritative


def test_load_account_domain_product_groups_excludes_tombstones(
    monkeypatch, tmp_path,
) -> None:
    import settings as Settings
    from server.manager.storage.account_domain.local import LocalAccountDomainStore
    from server.modules.products import product_group_store

    database = tmp_path / "account-domain.sqlite"
    monkeypatch.setattr(Settings, "CACHE_DB_PATH", database)
    store = LocalAccountDomainStore(database)
    store.upsert_local(
        principal="alice",
        entity_type="product_group",
        entity_id="pg-live",
        payload={"id": "pg-live", "paths": ["Product/A"]},
        manager_id="test",
    )
    store.upsert_local(
        principal="alice",
        entity_type="product_group",
        entity_id="pg-deleted",
        payload={"id": "pg-deleted", "paths": ["Product/Deleted"]},
        manager_id="test",
        deleted=True,
    )
    store.upsert_local(
        principal="bob",
        entity_type="product_group",
        entity_id="pg-other-owner",
        payload={"id": "pg-other-owner", "paths": ["Product/B"]},
        manager_id="test",
    )

    assert product_group_store.load_account_domain_product_groups("alice") == [
        {"id": "pg-live", "paths": ["Product/A"]},
    ]
    monkeypatch.setattr(
        product_group_store, "load_product_groups", lambda owner: [
            {"id": "pg-deleted", "paths": ["Product/StaleLegacy"]},
            {"id": "pg-live", "paths": ["Product/StaleLive"]},
        ],
    )
    rows = product_group_store.load_authoritative_product_groups("alice")
    assert [(row["id"], row["paths"]) for row in rows] == [("pg-live", ["Product/A"])]


def test_grouped_ic_scope_is_resolved_to_shared_owner_authority(monkeypatch) -> None:
    configuration = {
        "payload": {
            "shared": {},
            "analyses": {"ic": {
                "schema_version": 2,
                "configuration_groups": [{
                    "config_group_id": "icg-day",
                    "batch_id": "icb-day",
                    "factor_ref": "factor:v1:owner:path:roc:commit:blob",
                    "product_scope_ref": "product-group:pg-day",
                    "entry_delay_bars": 0,
                    "horizon": {"sampling": "scale_aware"},
                    "methods": ["rank"],
                    "return_price_basis": "next_open_to_open_adjusted",
                }],
                "product_selections": {
                    "product-group:pg-day": {
                        "product_path_selection_id": "product-group:pg-day",
                        "paths": ["Product/ForgedClientPath"],
                    },
                },
                "execution": {"settings": {}},
            }},
            "ui": {},
        },
    }
    monkeypatch.setattr(
        "server.services.frozen_product_scope._product_group_index",
        lambda owner: {
            "product-group:pg-day": {
                "id": "pg-day",
                "name": "CNFuturesDay",
                "paths": ["Product/Futures/CNFutures/_products/AP.CZC"],
                "current_revision_ref": "product-group-revision:pg-day-r1",
            },
        },
    )

    frozen = freeze_product_scope(configuration, owner="alice", analyses=["ic"])
    payload = frozen["payload"]

    assert payload["analyses"]["ic"]["configuration_groups"][0][
        "product_scope_ref"
    ] == "product-group:pg-day"
    assert "product_selections" not in payload["analyses"]["ic"]
    assert payload["shared"]["product_selections"] == {
        "product-group:pg-day": {
            **scope_metadata(["Product/Futures/CNFutures/_products/AP.CZC"]),
            "id": "product-group:pg-day",
            "label": "CNFuturesDay",
            "paths": ["Product/Futures/CNFutures/_products/AP.CZC"],
            "origin": "catalog",
            "product_group_template_id": "pg-day",
            "product_group_revision_ref": "product-group-revision:pg-day-r1",
        },
    }


def test_freeze_product_scope_removes_repeated_execution_projections() -> None:
    configuration = {
        "payload": {
            "schema_version": 1,
            "shared": {
                "factor_families": [{"alias": "Momentum"}],
                "factors": [{
                    "alias": "Momentum|N:20",
                    "factor_family_alias": "Momentum",
                    "factor_owner_ref": "alice",
                    "owner_ref": "alice",
                    "factor_family_ref": "Momentum",
                    "family_ref": "Momentum",
                    "factor_params": [{"alias": "N", "value": 20}],
                    "params": [{"alias": "N", "value": 20}],
                }],
            },
            "analyses": {"backtest": {
                "factor_mode": "auto",
                "execution": {"settings": {"factor_mode": "auto"}},
                "groups": [{
                    "id": "group-a",
                    "factorAlias": "Momentum|N:20",
                    "factorAliases": ["Momentum|N:20"],
                }],
            }},
            "ui": {"backtest": {
                "mounted_tabs": ["factor"],
                "settings": {"factor_mode": "auto"},
            }},
        }
    }

    payload = freeze_product_scope(
        configuration, owner="alice", analyses=["backtest"]
    )["payload"]

    assert "factor_mode" not in payload["analyses"]["backtest"]
    assert payload["analyses"]["backtest"]["execution"]["settings"] == {
        "factor_mode": "auto"
    }
    assert "settings" not in payload["ui"]["backtest"]
    assert payload["ui"]["backtest"]["mounted_tabs"] == ["factor"]
    assert "factorAlias" not in payload["analyses"]["backtest"]["groups"][0]
    assert payload["shared"]["factors"][0] == {
        "alias": "Momentum|N:20",
        "factor_family_alias": "Momentum",
        "factor_owner_ref": "alice",
            "factor_family_ref": "Momentum",
            "family_ref": "Momentum",
            "factor_params": [{"alias": "N", "value": 20}],
    }


def test_freeze_product_scope_is_shared_by_ic_and_backtest() -> None:
    configuration = {
        "payload": {
            "schema_version": 1,
            "shared": {"factor_families": [], "factors": []},
            "analyses": {
                "ic": {
                    "product_path_selection_id": "scope-a",
                    "product_selections": {
                        "scope-a": {"paths": ["Product/A"]}
                    },
                },
                "backtest": {
                    "groups": [{"product_path_selection_id": "scope-a"}]
                },
            },
            "ui": {},
        }
    }

    payload = freeze_product_scope(
        configuration, owner="alice", analyses=["ic", "backtest"]
    )["payload"]

    assert payload["shared"]["product_selections"]["scope-a"]["paths"] == [
        "Product/A"
    ]
    assert "product_selections" not in payload["analyses"]["ic"]
    assert payload["analyses"]["ic"]["product_path_selection_id"] == "scope-a"


def test_ic_frozen_scope_and_settings_have_one_runspec_source(monkeypatch) -> None:
    configuration = {
        "configuration_id": "config-ic",
        "revision": 3,
        "fingerprint": "sha256:config-ic",
        "payload": {
            "schema_version": 1,
            "shared": {"factors": []},
            "analyses": {"ic": {
                "product_path_selection_id": "scope-a",
                "product_selections": {"scope-a": {"paths": ["Product/A"]}},
                "start_date": "2026-01-01",
                "execution": {"settings": {
                    "start_date": "2026-01-01",
                    "end_date": "2026-01-31",
                }},
            }},
            "ui": {"ic": {"settings": {"start_date": "2026-01-01"}}},
        },
    }
    frozen = freeze_product_scope(configuration, owner="alice", analyses=["ic"])
    analysis = frozen["payload"]["analyses"]["ic"]
    assert analysis == {
        "product_path_selection_id": "scope-a",
        "execution": {"settings": {
            "start_date": "2026-01-01", "end_date": "2026-01-31",
        }},
    }
    assert "settings" not in frozen["payload"]["ui"]["ic"]

    execution = _execution_payload(frozen, "ic")
    assert execution["start_date"] == "2026-01-01"
    assert execution["end_date"] == "2026-01-31"
    product = object()
    monkeypatch.setattr(
        "tools.products.product_path_selection.resolve_products_from_paths",
        lambda paths: (paths, [product]),
    )
    selection = selection_from_request(execution)
    assert selection.selected_paths == ["Product/A"]
    assert selection.products == [product]


def test_incomplete_frozen_scope_does_not_read_current_product_group(monkeypatch):
    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products.load_product_groups",
        lambda _owner: pytest.fail("a frozen scope must not read the current catalog"),
    )
    with pytest.raises(ValueError, match="scope-a"):
        selection_from_request({
            "product_path_selection_id": "scope-a",
            "product_selections": {"scope-a": {}},
        })


def test_frozen_shared_selection_reaches_backtest_catalog_planner() -> None:
    path = "Futures/Treasury/_products/T.CFE"
    configuration = {
        "configuration_id": "config-a",
        "revision": 2,
        "fingerprint": "sha256:config-a",
        "payload": {
            "schema_version": 1,
            "shared": {"factor_families": [], "factors": []},
                "analyses": {"backtest": {
                    "execution": {"settings": {}},
                    "groups": [{"id": "treasury", "product_path_selection_id": "scope-a"}],
                "product_selections": {
                    "scope-a": {"paths": [path]}
                },
            }},
            "ui": {},
        },
    }
    frozen = freeze_product_scope(
        configuration, owner="alice", analyses=["backtest"]
    )
    requests = catalog_staging_requests({"configuration": frozen["payload"]})
    assert [item["paths"] for item in requests] == [[path], [path]]
    assert all(item["scope_ref"] == "scope-a" for item in requests)


def test_execution_excludes_unselected_incomplete_temporary_factor():
    from tools.factors.formula_identity import freeze_factor_identity
    def factor(name, params=None):
        return freeze_factor_identity(
            owner_ref='principal:alice', family_alias=name, factor_alias=name,
            family_formula_fingerprint='a' * 64,
            self_formula_fingerprint=('b' if name == 'Parent' else 'c') * 64,
            params=params or {},
        )
    child = {**factor('Child'), 'temporary': True, 'source_kind': 'transient',
             'source_code': 'class Child: pass'}
    parent = factor('Parent', {'P': child['ref']})
    unused = {**factor('Unused'), 'ref': 'factor:v2:unused',
              'temporary': True, 'source_kind': 'transient'}
    configuration = {'payload': {'shared': {
        'factors': [parent], 'temporary_objects': {'factors': [unused, child]},
    }, 'analyses': {'ic': {}}, 'ui': {}}}
    frozen = freeze_product_scope(configuration, owner='alice', analyses=['ic'])
    records = frozen['payload']['shared']['factors']
    assert {record['ref'] for record in records} == {parent['ref'], child['ref']}
    assert next(item for item in records if item['ref'] == child['ref'])['source_code']
    assert len(configuration['payload']['shared']['temporary_objects']['factors']) == 2

    # Missing source on a dependency is still an error, never silently skipped.
    import pytest
    child.pop('source_code')
    with pytest.raises(ValueError, match='缺少冻结源码'):
        freeze_product_scope(configuration, owner='alice', analyses=['ic'])


def test_shared_group_legacy_category_identity_uses_author_not_viewer(monkeypatch):
    from server.modules.products import product_group_store as store
    monkeypatch.setattr(store, "load_product_groups", lambda owner: [])
    values = store.load_authoritative_product_groups("viewer", domain_rows=[{
        "principal": "author", "entity_id": "group-one", "deleted": False,
        "payload": {"id": "group-one", "name": "Shared", "paths": [], "category_ids": ["metals"]},
    }])
    assert values[0]["category_ids"] == ["author:metals"]
