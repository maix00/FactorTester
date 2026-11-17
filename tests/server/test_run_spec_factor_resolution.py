from types import SimpleNamespace

import pytest

from server.services.run_spec_resolution.factors import RunFactorResolver
from server.jobs.dispatch.research_runners import _typed_ic_execution_payload
from tools.factors.formula_identity import freeze_factor_identity


def frozen(alias, family, params, *, owner="principal:alice"):
    return freeze_factor_identity(
        owner_ref=owner,
        family_alias=family,
        factor_alias=alias,
        family_formula_fingerprint="a" * 64,
        self_formula_fingerprint="b" * 64,
        params=params,
    )


def test_shared_resolver_passes_complete_multilevel_graph(monkeypatch):
    leaf = frozen("Leaf", "Leaf", {})
    child = {
        **frozen("Child|P:[Leaf]", "Child", {"P": leaf["ref"]}),
        "factor_dependencies": [leaf],
    }
    parent = {
        **frozen("Parent|P:[Child|P:[Leaf]]", "Parent", {"P": child["ref"]}),
        "factor_dependencies": [child],
    }
    captured = {}

    def resolve(record, **kwargs):
        captured["record"] = record
        captured["index"] = kwargs["frozen_by_ref"]
        return SimpleNamespace(alias=record["alias"])

    monkeypatch.setattr(
        "server.services.factor_inputs.resolver.resolve_factor_param_value",
        resolve,
    )
    result = RunFactorResolver(
        owner="alice", frozen_factors=[parent],
    ).resolve(factor_ref=parent["ref"])

    assert result.alias == parent["alias"]
    assert set(captured["index"]) == {parent["ref"], child["ref"], leaf["ref"]}
    assert captured["record"]["factor_dependencies"][0]["ref"] == child["ref"]


def test_frozen_reference_disambiguates_aliases_without_scanning_graph(monkeypatch):
    first = frozen("Momentum", "Momentum", {}, owner="principal:alice")
    second = frozen("Momentum", "Momentum", {}, owner="principal:bob")
    resolver = RunFactorResolver(owner="alice", frozen_factors=[first, second])

    with pytest.raises(ValueError, match="不能唯一确定冻结因子: Momentum"):
        resolver.resolve(alias="Momentum")

    class LookupOnlyRecords(list):
        def __iter__(self):
            raise AssertionError("an explicit factor ref should only use the ref index")

    resolver.records = LookupOnlyRecords(resolver.records)
    monkeypatch.setattr(
        "server.services.factor_inputs.resolver.resolve_factor_param_value",
        lambda record, **_kwargs: record["ref"],
    )

    assert resolver.resolve(factor_ref=second["ref"], alias="Momentum") == second["ref"]
    with pytest.raises(ValueError, match="不能唯一确定冻结因子: factor:v2:missing"):
        resolver.resolve(factor_ref="factor:v2:missing", alias="Momentum")


def test_external_artifact_precedes_registry_for_frozen_factor(monkeypatch):
    record = frozen("external_momentum", "external_momentum", {})
    attached = SimpleNamespace(alias="external_momentum")
    monkeypatch.setattr(
        "server.services.external_factor_artifacts.factor_by_alias",
        lambda artifacts, alias: attached if alias == record["alias"] else None,
    )
    monkeypatch.setattr(
        "server.services.factor_registry.factor_from_alias",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("an attached factor must not fall back to the registry")
        ),
    )
    monkeypatch.setattr(
        "server.services.factor_inputs.resolver.resolve_factor_param_value",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("an attached factor has no local source to resolve")
        ),
    )

    resolved = RunFactorResolver(
        owner="alice",
        frozen_factors=[record],
        external_factor_artifacts=[{"artifact_id": "external_momentum:sha256"}],
    ).resolve(factor_ref=record["ref"])

    assert resolved is attached


def test_frozen_factor_source_resolves_as_its_declared_owner(monkeypatch):
    record = frozen(
        "CA|$F:1m",
        "CA",
        {},
        owner="GTHT@MaxJJW@392452984564",
    )
    captured = {}
    monkeypatch.setattr(
        "server.services.external_factor_artifacts.factor_by_alias",
        lambda *_args, **_kwargs: None,
    )

    def resolve(_record, **kwargs):
        captured["owner"] = kwargs["username"]
        return SimpleNamespace(alias=_record["alias"])

    monkeypatch.setattr(
        "server.services.factor_inputs.resolver.resolve_factor_param_value",
        resolve,
    )

    factor = RunFactorResolver(
        owner="GTHT@testA@545963541963",
        frozen_factors=[record],
    ).resolve(factor_ref=record["ref"])

    assert factor.alias == record["alias"]
    assert captured["owner"] == "GTHT@MaxJJW@392452984564"


def test_typed_ic_projection_preserves_full_records_and_selects_root():
    child = frozen("Child", "Child", {})
    parent = {
        **frozen("Parent|P:[Child]", "Parent", {"P": child["ref"]}),
        "factor_dependencies": [child],
    }
    payload = {
        "factors": [parent, child],
        "run_spec": {
            "configuration": {"shared": {
                "factors": [parent, child],
                "product_selections": {"scope": {"paths": ["/products/a"]}},
            }},
            "typed_ic": {
                "authoring_core_tests": [{
                    "request_ref": "request",
                    "product_scope_refs": ["scope"],
                    "factor_refs": [parent["ref"]],
                    "entry_delay_bars": [0],
                    "methods": ["rank"],
                }],
                "resolved_horizons_by_request": {
                    "request": {parent["ref"]: [{"physical_frequency": "1d"}]},
                },
            },
        },
    }

    projected = _typed_ic_execution_payload(payload)

    assert projected["factor_ref"] == parent["ref"]
    assert projected["factors"] == [parent, child]
    assert projected["factors"][0]["factor_dependencies"] == [child]
