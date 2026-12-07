from __future__ import annotations

import json
from types import SimpleNamespace

from click.testing import CliRunner

from server.services.execution_plans import document, encode
from server.services.factor_strategy_templates import compile_factor_strategy_bindings, factor_strategy_catalog
from tools.cli.identities.factor import freeze_factor_identity
from tools.cli.app import cli
from tools.cli.commands import strategy_intent as commands

FACTORS = [
    freeze_factor_identity(
        owner_ref="principal:alice", family_alias=name, factor_alias=name,
        family_formula_fingerprint="a" * 64, self_formula_fingerprint="b" * 64,
    )
    for name in ("Signal", "Gate", "Size")
]
SIGNAL, GATE, SIZE = (item["ref"] for item in FACTORS)
TEMPLATE = "nautilus-factor-strategy:cross-sectional-group"
SCOPE = "product-group:rates"


class _FakeClient:
    def __init__(self):
        template = self.list_factor_strategy_templates()[0]
        assert template["template_ref"] == TEMPLATE
        self.payload = {
            "schema_version": 3,
            "shared": {"factors": FACTORS},
            "ui": {},
            "analyses": {"backtest": {"factor_strategy_bindings": [{
                "binding_id": "tr-strategy-binding:A1", "strategy_id": "A1",
                "template_ref": TEMPLATE, "revision_ref": template["revision_ref"],
                "product_group_ref": SCOPE, "factor_bindings": {"signal": SIGNAL},
                "parameters": {}, "custom": {"preserved": True},
            }]}},
        }
        self.configuration = {
            "revision": 4, "payload": self.payload,
            "execution_plan": {
                "plan_version": 2,
                "run_spec": {"configuration": self.payload, "analyses": ["backtest"], "output_requests": ["backtest_orders"]},
                "execution": {"mode": "auto", "manager_id": "local", "bundles": [{"bundle_id": "Local", "owner": "platform"}],
                              "resolved": {"target": "old"}, "resolved_ref": "old-ref"},
            },
        }
        self.updated = None

    def list_factor_strategy_templates(self):
        return factor_strategy_catalog()["items"]

    def get_workspace_configuration(self, workspace_id):
        assert workspace_id == "workspace-1"
        return self.configuration

    def update_workspace_configuration(self, workspace_id, *, expected_revision, execution_plan):
        assert (workspace_id, expected_revision) == ("workspace-1", 4)
        payload = encode(execution_plan)
        compile_factor_strategy_bindings(payload)
        self.updated = document(payload)
        return {"revision": 5, "payload": payload}


def _install(monkeypatch):
    fake = _FakeClient()
    state = SimpleNamespace(workspace_id="workspace-1", configuration_revision=4)
    monkeypatch.setattr(commands, "client_from_config", lambda: fake)
    monkeypatch.setattr(commands, "load_state", lambda: state)
    monkeypatch.setattr(commands, "save_state", lambda value: None)
    return fake


def test_describe_returns_registered_templates_and_show_lists_existing_bindings(monkeypatch):
    _install(monkeypatch)
    runner = CliRunner()
    described = runner.invoke(cli, ["strategy", "intent", "describe", "--json"])
    shown = runner.invoke(cli, ["strategy", "intent", "show", "--group", "A1", "--json"])
    assert described.exit_code == 0, described.output
    templates = json.loads(described.output)["templates"]
    assert {template["kind"] for template in templates} == {"cross_sectional_group", "threshold"}
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.output)["strategies"][0]["strategy_id"] == "A1"


def test_configure_updates_canonical_binding_and_preserves_execution_choices(monkeypatch):
    fake = _install(monkeypatch)
    result = CliRunner().invoke(cli, [
        "strategy", "intent", "configure", "A1",
        "--role", f"screen={GATE}", "--screen-rule", "gte", "--screen-lower", "1.5",
        "--role", f"sizing={SIZE}", "--allocation-policy", "factor_sizing", "--json",
    ])
    assert result.exit_code == 0, result.output
    spec = fake.updated["run_spec"]
    binding, = spec["configuration"]["analyses"]["backtest"]["factor_strategy_bindings"]
    assert binding["factor_bindings"] == {"signal": SIGNAL, "screen": GATE, "sizing": SIZE}
    assert binding["parameters"]["screen_lower"] == 1.5
    assert binding["custom"] == {"preserved": True}
    assert "groups" not in spec["configuration"]["analyses"]["backtest"]
    assert spec["output_requests"] == ["backtest_orders"]
    assert fake.updated["execution"] == {
        "mode": "auto", "manager_id": "local", "bundles": [{"bundle_id": "Local", "owner": "platform"}],
    }
    assert json.loads(result.output)["revision"] == 5


def test_configure_can_create_an_executable_strategy_from_the_catalog(monkeypatch):
    fake = _install(monkeypatch)
    result = CliRunner().invoke(cli, [
        "strategy", "intent", "configure", "B2", "--template", TEMPLATE,
        "--product-group", SCOPE, "--role", f"signal={SIGNAL}",
        "--parameter", "split_count=4", "--parameter", "group_index=2", "--json",
    ])
    assert result.exit_code == 0, result.output
    payload = fake.updated["run_spec"]["configuration"]
    first, second = compile_factor_strategy_bindings(payload)
    assert first["strategy_id"] == "A1"
    assert second["strategy_id"] == "B2"
    assert second["product_group_ref"] == SCOPE
    assert second["parameters"]["split_count"] == 4
    assert second["parameters"]["group_index"] == 2


def test_configure_rejects_unfrozen_or_disabled_factor_roles_without_mutation(monkeypatch):
    fake = _install(monkeypatch)
    runner = CliRunner()
    for option, expected in [
        (f"screen={GATE}", "screen factor role is disabled"),
        (f"entry={GATE}", "incompatible strategy roles"),
        ("screen=factor:v2:" + "z" * 43, "not frozen in this workspace"),
        ("screen=Gate", "factor:v2"),
    ]:
        result = runner.invoke(cli, ["strategy", "intent", "configure", "A1", "--role", option])
        assert result.exit_code != 0 and expected in result.output, result.output
    assert fake.updated is None
