"""Real HTTP chart forwarding; deterministic provider and OIDC introspection."""
from dataclasses import asdict
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
import threading
import time
from urllib.error import HTTPError
import pytest

from server.jobs.dispatch.node_market import NodeMarketHandler
from server.jobs.dispatch.node_service import ExecutionNodeService
from server.jobs.repository.sqlite import JobRepository
from server.identity.service_access import ServiceHTTPClient, ServiceTokenVerifier
from server.manager.services.execution_market import read_node_market
from tests.server.test_execution_data_binding import _offer,_target

ROOT = Path(__file__).resolve().parents[2]


def read_chart(*,offer,query):
    return {"data":[{"time":123,"close":1}],"product":offer.product_ref}


def read_adjustment_rows(*, offer, column_ref, contract_uids, start_date, end_date, max_rows):
    assert offer.installation.node_id == "node-b"
    assert column_ref["column_key"] == "close_adjusted"
    assert contract_uids == ["CFFEX|F|T|2403"]
    assert (start_date, end_date, max_rows) == ("2024-02-01", "2024-02-05", 500)
    return {
        "contract_intervals": [{
            "contract_uid": "CFFEX|F|T|2403",
            "start_day": "2024-02-01", "end_day": "2024-02-05",
        }],
        "rows": [{
            "contract_uid": "CFFEX|F|T|2403",
            "trading_day": "2024-02-05", "value": "100.25",
        }],
    }


@pytest.fixture
def node(tmp_path,monkeypatch):
    offer=_offer()
    class Identity:
        manager="manager-a"
        def client_credentials(self,**_):return {"access_token":"test-token","expires_in":60}
        def introspect(self,_):return {"active":True,"iss":"https://identity/realms/test","aud":["market"],"exp":time.time()+60,"sub":"manager", "tr_manager_id":self.manager,"tr_principals":["alice"],"scope":"tr:market:read"}
    identity=Identity()
    descriptor={"target":asdict(_target()),"service_port":8000,"offers":[asdict(offer)],"runtime_adapters":{offer.source_ref:{"member_key":"minute","adapter_id":"v1","frequency":"MIN1","instrument_scope":"physical_contract","clock_policy":"end"}}}
    class Handler(NodeMarketHandler):pass
    Handler.state=SimpleNamespace(session=lambda _:None,descriptors=lambda:[descriptor],provider="tests.server.test_execution_node_market:read_chart",execution_token_verifier=ServiceTokenVerifier(identity,issuer="https://identity/realms/test",audience="market"))
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    descriptor['market_endpoint']=f'http://127.0.0.1:{server.server_port}'
    repo=JobRepository(tmp_path/'manager.sqlite')
    service=ExecutionNodeService(repo,manager_id='manager-a');route=service.register('node-b',descriptor)
    state=SimpleNamespace(server_id='manager-a',job_repository=repo)
    monkeypatch.setattr('server.manager.services.execution_market.configured_client',lambda _:identity)
    yield state,identity,{"route_id":route['route_id'],"source_ref":offer.source_ref,"product_ref":offer.product_ref,"chart_range":"month","max_points":100}
    server.shutdown();server.server_close();thread.join()


def test_manager_forwards_bounded_exact_source_to_node(node):
    state,_,payload=node
    value=read_node_market(state,principal='alice',payload=payload)
    assert len(value['data'])==1 and value['source_ref']==payload['source_ref']
    assert value['node_id']=='node-b'


def test_node_serves_bounded_bundle_declared_adjustment_history(tmp_path, monkeypatch):
    from dataclasses import asdict
    from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
    from traderesearch_data.execution import BarOffer, BundleInstallation
    from tools.data.types import DataColumnRef

    raw = json.loads((ROOT / "sources/Local/bundle.json").read_text())
    member = next(item for item in raw["members"] if item["id"] == "LocalCNFuturesMIN1")
    member["integrations"]["nautilus_adjustment_reader"] = (
        "tests.server.test_execution_node_market:read_adjustment_rows"
    )
    bundle = parse_bundle_manifest(raw)
    fingerprint = bundle_content_fingerprint(bundle)
    installation = BundleInstallation(
        authority="manager-a", node_id="node-b", installation_id="local-b",
        bundle_id=bundle.bundle_id, bundle_version=bundle.version,
        bundle_fingerprint=fingerprint, owner="platform",
    )
    offer = BarOffer(
        installation=installation, member_id="LocalCNFuturesMIN1",
        product_ref="product:Product/Futures/ContinuousSeries/_products/T.CFE::main",
        bar_spec="1-MINUTE-LAST-EXTERNAL", price_basis="raw",
        time_semantics="interval_end", fields=("close",),
        coverage_start_ns=1, coverage_end_ns=2, available=True,
    )
    column = bundle.members[0].data_columns[0]
    reference = DataColumnRef(
        column_key=column.key, factor_name_token=column.factor_name_token,
        value_type=column.value_type, authority=installation.authority,
        bundle_id=installation.bundle_id, bundle_version=installation.bundle_version,
        bundle_fingerprint=installation.bundle_fingerprint, member_id=offer.member_id,
        installation_ref=installation.installation_ref, node_id=installation.node_id,
        product_ref=offer.product_ref, series_ref=offer.product_ref,
        source_column=column.source_column, native_column=column.native_column,
        adjustment=asdict(column.adjustment),
    )
    descriptor = {
        "target": asdict(_target()), "service_port": 8000,
        "offers": [{**asdict(offer), "source_ref": offer.source_ref}],
        "runtime_adapters": {}, "market_endpoint": "",
    }

    class Identity:
        manager = "manager-a"
        def client_credentials(self, **_):
            return {"access_token": "test-token", "expires_in": 60}
        def introspect(self, _):
            return {
                "active": True, "iss": "https://identity/realms/test",
                "aud": ["market"], "exp": time.time() + 60,
                "sub": "manager", "tr_manager_id": self.manager,
                "tr_principals": ["alice"], "scope": "tr:market:read",
            }

    identity = Identity()
    Handler = type("AdjustmentHandler", (NodeMarketHandler,), {})
    Handler.state = SimpleNamespace(
        descriptors=lambda: [descriptor],
        execution_token_verifier=ServiceTokenVerifier(
            identity, issuer="https://identity/realms/test", audience="market",
        ),
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr("sources.registry.installed_bundles", lambda: (bundle,))
    try:
        client = ServiceHTTPClient(
            f"http://127.0.0.1:{server.server_port}", oidc=identity,
            response_limit=4 * 1024 * 1024, scope="tr:market:read",
        )
        result = client.post_json("/api/execution/market/adjustment-inputs", {
            "principal": "alice", "source_ref": offer.source_ref,
            "product_ref": offer.product_ref,
            "installation": asdict(installation),
            "column_ref": reference.manifest(),
            "contract_uids": ["CFFEX|F|T|2403"],
            "start_date": "2024-02-01", "end_date": "2024-02-05",
            "max_rows": 500,
        })
    finally:
        server.shutdown(); server.server_close(); thread.join()

    assert result["node_id"] == "node-b"
    assert result["source_ref"] == offer.source_ref
    assert result["column_ref"] == reference.manifest()
    assert result["rows"][0]["value"] == "100.25"


@pytest.mark.parametrize('change,principal', [({'max_points':5001},'alice'),({'chart_range':'all'},'alice'),({'source_ref':'other'},'alice'),({},'bob')])
def test_invalid_or_unauthorized_requests_never_use_local_fallback(node,change,principal):
    state,_,payload=node
    with pytest.raises((PermissionError,ValueError,HTTPError)):
        read_node_market(state,principal=principal,payload={**payload,**change})


def test_node_freezes_settlement_only_for_the_bound_installation(node, monkeypatch):
    from server.jobs.dispatch import node_settlement
    from tests.server.test_execution_data_binding import _requirement

    state, identity, chart = node
    service = ExecutionNodeService(state.job_repository, manager_id=state.server_id)
    offer = _offer()
    calls = []

    def freeze(**kwargs):
        calls.append(kwargs)
        return {
            "rule_set_ref": "fixture:CFFEX:rules",
            "settlement_inputs": {
                "T2403.CFFEX": {
                    "contract_uid": "CFFEX|F|T|2403",
                    "source_sha256": "a" * 64,
                    "trading_days": ["2024-01-02"],
                    "settlement_records_sha256": "b" * 64,
                },
            },
        }

    member = SimpleNamespace(id=offer.member_id, integrations={
        "nautilus_settlement_plan": "fixture.settlements:freeze",
        "nautilus_settlement_input": "fixture.settlements:read",
    })
    bundle = SimpleNamespace(bundle_id="cn-data", version="1", members=(member,))
    monkeypatch.setattr("sources.registry.installed_bundles", lambda: (bundle,))
    monkeypatch.setattr(node_settlement, "bundle_content_fingerprint", lambda _: offer.installation.bundle_fingerprint)
    monkeypatch.setattr(node_settlement, "import_module", lambda _: SimpleNamespace(freeze=freeze))
    endpoint = service.directory()[0]["capabilities"]["market_endpoint"]
    client = ServiceHTTPClient(endpoint, oidc=identity, scope="tr:market:read")
    selected = {
        "requirement": asdict(_requirement()), "source_ref": offer.source_ref,
        "installation": asdict(offer.installation),
    }
    payload = {
        "principal": "alice", "route_id": chart["route_id"], "inputs": [selected],
        "start_ns": 100, "end_ns": 200,
    }
    for change, status in (
        ({"principal": "bob"}, 403),
        ({"route_id": "obsolete"}, 422),
        ({"start_ns": 99}, 422),
        ({"inputs": [{**selected, "source_ref": "another-installation"}]}, 422),
        ({"inputs": [{**selected, "installation": {**selected["installation"], "bundle_version": "2"}}]}, 422),
    ):
        with pytest.raises(HTTPError) as error:
            client.post_json(node_settlement.SETTLEMENT_PLAN_PATH, {**payload, **change})
        assert error.value.code == status
    assert not calls
    result = client.post_json(node_settlement.SETTLEMENT_PLAN_PATH, payload)
    assert result["route_id"] == payload["route_id"]
    assert result["plan"]["rule_set_ref"] == "fixture:CFFEX:rules"
    assert list(result["plan"]["settlement_inputs"]) == ["T2403.CFFEX"]
    invoked, = calls
    bound, = invoked["inputs"]
    assert bound.offer == offer
    assert (invoked["start_ns"], invoked["end_ns"]) == (100, 200)

    history = {"source_bars": 30, "trading_days": 0, "elapsed_ns": 0, "full_partitions": 0}
    client.post_json(node_settlement.SETTLEMENT_PLAN_PATH, {**payload, "history_requirement": history})
    assert asdict(calls[-1]["history_requirement"]) == history
    with pytest.raises(HTTPError) as error:
        client.post_json(node_settlement.SETTLEMENT_PLAN_PATH, {
            **payload, "history_requirement": {**history, "source_bars": 10_000_001},
        })
    assert error.value.code == 422
    calls.pop()

    from server.manager.services import execution_settlement
    from server.modules.nautilus_workbench import execution_nodes
    from server.modules.research import research_jobs
    from server.services.nautilus_bridge.config import freeze_instrument_execution_policy
    from server.services.research_run_context import RunRequestError
    from server.services.research_run_identity import hash_run_spec

    binding = service.bind(
        target=asdict(_target()), requirements=[selected["requirement"]],
        selections={offer.product_ref: offer.source_ref}, test_type="backtest",
    )
    policy = freeze_instrument_execution_policy(preset="custom").manifest()
    policy_path = "instrument_execution_policy.daily_settlement"
    settings = {
        "instrument_execution_policy": policy,
        "factor_warmup": {"mode": "disabled", "diagnostic_only": True},
        "start_utc": "1970-01-01T00:00:00.000000100Z",
        "end_utc": "1970-01-01T00:00:00.000000200Z",
    }
    contract = {
        "settings": dict(settings),
        "blockers": [{"path": policy_path, "reason": "unresolved"}],
        "fields": [{"path": policy_path, "status": "unsupported"}],
    }
    configuration = {"analyses": {"backtest": {"execution": {
        "nautilus_contract": contract, "settings": dict(settings),
    }}}}
    from copy import deepcopy

    pending = {
        "analyses": ["backtest"], "run_spec": {"configuration": configuration},
        "frozen_configuration": {"payload": deepcopy(configuration)},
    }
    initial_hash = hash_run_spec(pending["run_spec"])
    monkeypatch.setattr(research_jobs, "_prepare_local_research_run_request", lambda *_a, **_k: deepcopy(pending))
    monkeypatch.setattr(execution_nodes, "bind_prepared_execution", lambda *_a: binding)
    monkeypatch.setattr(execution_nodes, "node_service", lambda: service)
    monkeypatch.setattr(execution_settlement, "configured_client", lambda _: identity)
    submitted = research_jobs._prepare_research_run_request({
        "execution_selection": {"mode": "manual"},
    }, owner="alice")
    finalized = submitted["run_spec"]
    assert hash_run_spec(finalized) != initial_hash
    assert finalized["settlement_inputs"] == result["plan"]["settlement_inputs"]
    assert finalized["configuration"] == submitted["frozen_configuration"]["payload"]
    frozen = finalized["configuration"]["analyses"]["backtest"]["execution"]
    assert frozen["settings"]["instrument_execution_policy"]["settlement_rule_set_ref"] == result["plan"]["rule_set_ref"]
    assert frozen["nautilus_contract"]["blockers"] == []
    assert frozen["nautilus_contract"]["fields"][0]["status"] == "mapped"
    assert len(calls) == 2
    with pytest.raises(RunRequestError, match="authorization was denied"):
        research_jobs._prepare_research_run_request({
            "execution_selection": {"mode": "manual"},
        }, owner="bob")
    assert len(calls) == 2
