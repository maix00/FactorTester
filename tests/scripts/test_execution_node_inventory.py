"""The operator entry point delegates format-specific work to each Bundle."""
from dataclasses import asdict
import json
import sys
from types import ModuleType

import pytest

from scripts.server import execution_node_inventory as command
from traderesearch_data.bundles import bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.execution import BundleInstallation


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    value = {'schema_version': 1, 'bundle_id': 'RemoteAPI', 'version': '3',
        'label': 'API source', 'provisioner': 'user', 'execution_location': 'client',
        'entrypoints': [], 'product_bindings': [], 'members': [{
            'id': 'api-bars', 'kind': 'market_data', 'data_type': 'bar', 'frequency': 'MIN1',
            'related_members': [], 'integrations': {'execution_inventory': 'test_api_inventory:probe'},
            'update_policy': {'mode': 'mutable_history', 'revision_policy': 'provider_revision',
                              'max_staleness_seconds': 30, 'replay_policy': 'not_declared'}}]}
    bundle = parse_bundle_manifest(value)
    installation = BundleInstallation('personal-device', 'private-runtime', 'api-copy', bundle.bundle_id,
        bundle.version, bundle_content_fingerprint(bundle), 'alice')
    paths = {name: tmp_path / f'{name}.json' for name in ['bundle', 'installation', 'bindings']}
    paths['bundle'].write_text(json.dumps(value))
    paths['installation'].write_text(json.dumps(asdict(installation)))
    paths['bindings'].write_text(json.dumps([{'product_ref': 'product:A', 'member_id': 'api-bars',
                                             'source_product_ref': 'provider-A'}]))
    calls = []
    module = ModuleType('test_api_inventory')
    def probe(**kwargs):
        calls.append(kwargs)
        return {'records': [{'state': 'candidate'}], 'format': 'remote_api', 'applied': False}
    module.probe = probe
    monkeypatch.setitem(sys.modules, module.__name__, module)
    return paths, calls


def review(paths):
    return command.review(bundle_path=paths['bundle'], installation_path=paths['installation'],
        bindings_path=paths['bindings'], member_id='api-bars', data_root=paths['bundle'].parent)


def test_non_parquet_client_source_is_delegated_without_file_format_assumptions(inputs, monkeypatch):
    paths, calls = inputs
    def no_parquet(name, *args, **kwargs):
        assert 'parquet' not in name and 'LocalCNFutures' not in name
        return sys.modules[name]
    monkeypatch.setattr(command.importlib, 'import_module', no_parquet)
    result = review(paths)
    assert result['format'] == 'remote_api' and not result['applied']
    assert len(calls) == 1
    assert calls[0]['bindings'][0].source_product_ref == 'provider-A'
    assert calls[0]['installation'].authority == 'personal-device'


def test_stale_installation_is_rejected_before_import_or_network(inputs):
    paths, calls = inputs
    value = json.loads(paths['installation'].read_text()); value['bundle_version'] = 'old'
    paths['installation'].write_text(json.dumps(value))
    with pytest.raises(ValueError, match='installed Bundle'):
        review(paths)
    assert calls == []


def test_bindings_and_byte_budget_are_checked_before_source_activation(inputs):
    paths, calls = inputs
    paths['bindings'].write_text('[{"member_id":"other"}]')
    with pytest.raises(TypeError):
        review(paths)
    paths['bindings'].write_text(' ' * (1024 * 1024 + 1))
    with pytest.raises(ValueError, match='byte budget'):
        review(paths)
    assert calls == []


def test_duplicate_json_keys_are_not_silently_overwritten(tmp_path):
    path = tmp_path / 'duplicate.json'; path.write_text('{"authority":"a","authority":"b"}')
    with pytest.raises(ValueError, match='duplicate JSON'):
        command._json(path)
