from server.services.nautilus_bridge.catalog_plan import catalog_staging_requests


def test_catalog_plan_collects_frozen_paths():
    run_spec = {"configuration": {
        "shared": {"product_selections": {
            "scope-1": {"paths": [
                "Product/Futures/CNFutures/_products/T.CFE",
                "CFFEX|F|T|2403", "CFFEX|F|T|2406",
            ]},
        }},
        "analyses": {"backtest": {"groups": [
            {"id": "s1", "product_path_selection_id": "scope-1"},
            {"id": "s2", "product_path_selection_id": "scope-1"},
        ]}},
    }}
    assert catalog_staging_requests(run_spec) == [
        {
            "scope_ref": "scope-1", "role": "signal",
            "paths": ["Product/Futures/CNFutures/_products/T.CFE"],
            "strategy_ids": ["s1", "s2"],
        },
        {
            "scope_ref": "scope-1", "role": "execution",
            "paths": [
                "CFFEX|F|T|2403", "CFFEX|F|T|2406",
                "Product/Futures/CNFutures/_products/T.CFE",
            ],
            "strategy_ids": ["s1", "s2"],
        },
    ]


def test_catalog_plan_preserves_product_refs_without_source_or_product_imports():
    import subprocess
    import sys
    from pathlib import Path
    code = """
import sys
from server.services.nautilus_bridge.catalog_plan import catalog_staging_requests
path = 'Product/Futures/CNFutures/_products/AU.SHF'
spec = {'configuration':{'shared':{'product_selections':{'scope':{'paths':[path]}}},'analyses':{'backtest':{'groups':[{'id':'s','product_scope_ref':'scope'}]}}}}
assert catalog_staging_requests(spec)[0]['paths'] == [path]
assert not any(name == 'settings' or name.startswith(('sources.', 'tools.products.', 'nautilus_trader.')) for name in sys.modules)
"""
    subprocess.run([sys.executable, "-S", "-c", code], check=True,
                   capture_output=True, text=True, cwd=Path(__file__).resolve().parents[2])


def test_catalog_plan_keeps_continuous_series_as_distinct_signal_products():
    primary = "Product/Futures/CNFutures/_products/T.CFE/_series/primary_adjusted"
    secondary = "Product/Futures/CNFutures/_products/T.CFE/_series/secondary_adjusted"
    run_spec = {"configuration": {
        "shared": {"product_selections": {"scope": {"paths": [primary, secondary]}}},
        "analyses": {"backtest": {"groups": [{"id": "s", "product_scope_ref": "scope"}]}},
    }}
    requests = catalog_staging_requests(run_spec)
    assert requests[0] == {
        "scope_ref": "scope", "role": "signal",
        "paths": [primary, secondary], "strategy_ids": ["s"],
    }
    assert requests[1] == {
        "scope_ref": "scope", "role": "execution",
        "paths": [primary, secondary], "strategy_ids": ["s"],
    }


def test_catalog_plan_accepts_native_strategy_bindings_without_group_rows():
    path = "Product/Futures/CNFutures/_products/T.CFE"
    run_spec = {"configuration": {
        "shared": {"product_selections": {"scope": {"paths": [path]}}},
        "analyses": {"backtest": {"factor_strategy_bindings": [
            {"strategy_id": "native", "product_group_ref": "scope"},
        ]}},
    }}

    requests = catalog_staging_requests(run_spec)

    assert [(row["role"], row["paths"], row["strategy_ids"]) for row in requests] == [
        ("signal", [path], ["native"]), ("execution", [path], ["native"]),
    ]


def test_catalog_plan_rejects_conflicting_scope_before_staging():
    import pytest

    run_spec = {"configuration": {
        "shared": {"product_selections": {}},
        "analyses": {"backtest": {
            "groups": [{"id": "native", "product_scope_ref": "former-scope"}],
            "factor_strategy_bindings": [
                {"strategy_id": "native", "product_group_ref": "scope"},
            ],
        }},
    }}

    with pytest.raises(ValueError, match="conflicting product groups"):
        catalog_staging_requests(run_spec)
