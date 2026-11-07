from __future__ import annotations

from types import SimpleNamespace

from server.jobs.planning.grouped_research.settings import resolve_group_strategy_settings
from tools.factors.formula_identity import freeze_factor_identity


def test_group_run_resolves_frozen_external_factor_before_registry(monkeypatch) -> None:
    factor = SimpleNamespace(alias="external_momentum")
    frozen = freeze_factor_identity(
        owner_ref="alice",
        family_alias="external_momentum",
        factor_alias="external_momentum",
        family_formula_fingerprint="a" * 64,
        self_formula_fingerprint="b" * 64,
        params={},
    )
    selection = SimpleNamespace(selection_id="selection-1", products=())
    monkeypatch.setattr(
        "server.modules.shared.run_spec_resolution.products.selection_for_product_path_selection",
        lambda *args, **kwargs: selection,
    )
    monkeypatch.setattr(
        "server.services.external_factor_artifacts.factor_by_alias",
        lambda raw, alias: factor if alias == factor.alias else None,
    )
    monkeypatch.setattr(
        "server.services.factor_registry.factor_from_alias",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("registry must not resolve an attached external factor")
        ),
    )

    settings = resolve_group_strategy_settings(
        {
            "id": "group-1",
            "name": "external",
            "splitCount": 5,
            "groupIndex": 1,
            "factor_candidate_refs": [frozen["ref"]],
            "product_path_selection_id": "selection-1",
        },
        resolved_backtest_settings={"group-1": {}},
        fallback_group_settings={},
        page_uuid="",
            data={
                "factors": [frozen],
                "external_factor_artifacts": [{"artifact_id": "external_momentum:abc"}],
            },
        page_factors_dict={},
        selection_cache={},
        username="alice",
    )

    assert settings["factor"] is factor
    assert settings["product_path_selection"] is selection
