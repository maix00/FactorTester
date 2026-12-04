from tools.strategy_contract.family_catalog import (
    list_public_strategy_families, strategy_family,
)


def test_public_strategy_families_are_owned_by_tradresearch():
    families = {item["family_id"]: item for item in list_public_strategy_families()}
    assert families["threshold"]["name"] == "因子阈值策略家族"
    assert families["cross_sectional_group"]["name"] == "因子分组第N组策略家族"
    assert families["cross_sectional_group"]["parameters"] == [
        "split_count", "group_index", "screen_rule", "screen_lower", "screen_upper",
        "position_policy", "rebalance_trigger", "allocation_policy",
        "sizing_transform", "volatility_lookback", "volatility_warmup",
        "quantity_rounding_policy", "margin_target_ratio",
    ]
    assert strategy_family("threshold")["parameters"] == [
        "threshold_mode", "entry_threshold", "exit_threshold",
        "quantile_entry", "quantile_exit", "side_mode",
        "quantity_rounding_policy", "margin_target_ratio",
    ]


def test_catalog_has_one_import_path():
    from importlib.util import find_spec

    assert find_spec("server.services.strategy_family_catalog") is None
    assert find_spec("server.services.nautilus_bridge.strategy_family_catalog") is None


def test_manager_strategy_catalog_projects_the_shared_contract(monkeypatch):
    from flask import Flask
    from server.modules.research import research_bp
    from server.modules.research.job_api import read_routes

    monkeypatch.setattr(read_routes, "require_user", lambda: "catalog-test-user")
    app = Flask(__name__)
    app.register_blueprint(research_bp)

    response = app.test_client().get("/api/strategy-families")
    assert response.status_code == 200
    assert response.json == {"success": True, "families": list_public_strategy_families()}
