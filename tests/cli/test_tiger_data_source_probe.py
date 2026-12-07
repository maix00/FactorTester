"""Real local-cache behavior and Tiger API contract, without broker credentials."""
import importlib.util
import io
import json
import logging
from pathlib import Path
import sqlite3
import sys
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def probe(monkeypatch):
    monkeypatch.setattr(sys, 'dont_write_bytecode', True)
    spec = importlib.util.spec_from_file_location('tr_tiger_probe', ROOT / 'connectors/tiger/adapter.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    # main() suppresses SDK logging for its dedicated JSON subprocess. These
    # in-process tests must restore the host pytest process after each call.
    previous_disable = logging.root.manager.disable
    try:
        yield module
    finally:
        logging.disable(previous_disable)


def request(tmp_path, **kwargs):
    return {'cache_path': str(tmp_path / 'HK' / 'catalog.sqlite'), 'kind': 'stock', 'market': 'HK', **kwargs}


def test_sdk_stock_string_catalog_is_dynamic_paged_and_does_not_probe_each_symbol(probe, tmp_path):
    class API:
        calls = 0
        def get_symbols(self, *, market):
            assert market == 'HK'; self.calls += 1
            return [f'{i:05}' for i in range(5000)]
    client = API()
    result = probe._refresh(request(tmp_path), client)
    assert result['total'] == 5000 and client.calls == 1
    page = probe._page(request(tmp_path, page=100, limit=50))
    assert len(page['products']) == 50 and not page['has_more']
    assert page['products'][0]['source_product_ref'] == '04950'
    assert page['products'][0]['availability'] == 'not_probed'
    assert probe._page(request(tmp_path, query='0032', limit=50))['total'] == 11
    assert probe._page(request(tmp_path, query='%'))['total'] == 0
    assert client.calls == 1  # Cached pages/search never call the SDK.


def test_empty_or_failed_directory_preserves_complete_previous_snapshot(probe, tmp_path):
    client = SimpleNamespace(get_symbols=lambda **_: ['00700', '09988'])
    first = probe._refresh(request(tmp_path), client)
    with pytest.raises(ValueError, match='empty_catalog_uncertain'):
        probe._refresh(request(tmp_path), SimpleNamespace(get_symbols=lambda **_: []))
    with pytest.raises(ValueError, match='catalog_budget'):
        probe._refresh(request(tmp_path), SimpleNamespace(get_symbols=lambda **_: None))
    cached = probe._page(request(tmp_path))
    assert cached['total'] == 2 and cached['snapshot'] == first['snapshot']


def test_unchanged_revision_does_not_rebuild_directory(probe, tmp_path):
    client = SimpleNamespace(get_symbols=lambda **_: ['00700'])
    first = probe._refresh(request(tmp_path), client)
    with sqlite3.connect(request(tmp_path)['cache_path']) as db:
        db.execute("CREATE TRIGGER no_rebuild BEFORE DELETE ON products BEGIN SELECT RAISE(ABORT,'unnecessary rebuild'); END")
    assert probe._refresh(request(tmp_path), client)['snapshot'] == first['snapshot']


def test_probe_never_grabs_quote_permission_or_accepts_wrong_account_mode(probe, monkeypatch):
    quote_calls = []
    fallback_calls = []
    package = ModuleType('tigeropen')
    package.__path__ = []
    config_module = ModuleType('tigeropen.tiger_open_config')
    def slow_mac_probe():
        pytest.fail('blocking default-interface MAC discovery must not run')
    def fallback_mac():
        fallback_calls.append(True)
        return 'fallback-device-id'
    config_module.get_mac_address = slow_mac_probe
    config_module.fallback_get_mac_address = fallback_mac
    class Config:
        def __init__(self, **kwargs):
            self.device_id = config_module.get_mac_address()
            self.is_paper = False
        @property
        def account(self): return self._account
        @account.setter
        def account(self, value): self._account = value; self.is_paper = value.startswith('paper-')
    def client(config, *, is_grab_permission):
        quote_calls.append(is_grab_permission); return object()
    config_module.TigerOpenClientConfig = Config
    package.tiger_open_config = config_module
    quote_module = ModuleType('tigeropen.quote.quote_client')
    quote_module.QuoteClient = client
    monkeypatch.setitem(sys.modules, 'tigeropen', package)
    monkeypatch.setitem(sys.modules, 'tigeropen.tiger_open_config', config_module)
    monkeypatch.setitem(sys.modules, 'tigeropen.quote', ModuleType('tigeropen.quote'))
    monkeypatch.setitem(sys.modules, 'tigeropen.quote.quote_client', quote_module)
    credential = {'tiger_id': 'test-id', 'private_key': 'test-key', 'account': 'paper-account'}
    config, _ = probe._client({'mode': 'paper', 'credential': credential})
    assert config.device_id == 'fallback-device-id'
    assert fallback_calls == [True] and quote_calls == [False] and config.account == 'paper-account'
    with pytest.raises(ValueError, match='account_mode_mismatch'):
        probe._client({'mode': 'live', 'credential': credential})
    assert fallback_calls == [True, True] and quote_calls == [False]


def test_cached_page_does_not_import_sdk_or_open_credentials(probe, tmp_path, monkeypatch):
    monkeypatch.setattr(probe, '_client', lambda _: pytest.fail('SDK activated on a cached list'))
    assert probe.perform(request(tmp_path, operation='catalog_page'))['state'] == 'not_loaded'


def test_quote_checks_one_selected_snapshot_identity(probe, tmp_path, monkeypatch):
    probe._refresh(request(tmp_path), SimpleNamespace(get_symbols=lambda **_: ['00700']))
    calls = []
    def brief(symbols):
        calls.append(symbols); return [{'symbol': '00700'}]
    monkeypatch.setattr(probe, '_client', lambda _: (None, SimpleNamespace(get_stock_briefs=brief)))
    row = probe.perform(request(tmp_path, operation='quote_probe', mode='paper', product_ref='product:tiger:stock:HK:00700'))
    assert row['quote_status'] == 'received' and not row['realtime_validated']
    assert calls == [['00700']]
    with pytest.raises(ValueError, match='product_not_in_snapshot'):
        probe.perform(request(tmp_path, operation='quote_probe', mode='paper', product_ref='arbitrary-other-account-product'))
    assert len(calls) == 1


def test_sdk_errors_do_not_leak_credentials_or_raw_signed_messages(probe, monkeypatch, capsys):
    secret = 'THIS-IS-A-FAKE-KEY-THAT-MUST-NOT-APPEAR'
    monkeypatch.setattr(probe, 'perform', lambda _: (_ for _ in ()).throw(RuntimeError('permission denied ' + secret)))
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(b'{}')))
    probe.main()
    output = capsys.readouterr().out
    assert secret not in output and json.loads(output)['code'] == 'quote_permission_required'


@pytest.mark.parametrize(('provider_code', 'public_code'), [
    (1, 'provider_server_error'), (2, 'provider_network_timeout'),
    (4, 'provider_access_forbidden'), (4000, 'quote_permission_required'),
])
def test_provider_errors_use_safe_categories(probe, monkeypatch, capsys, provider_code, public_code):
    secret = 'SIGNED-REQUEST-MUST-NOT-LEAK'
    class FakeApiException(Exception):
        def __init__(self):
            self.code = provider_code
            super().__init__(f'code={provider_code} message={secret}')
    monkeypatch.setattr(probe, 'perform', lambda _: (_ for _ in ()).throw(FakeApiException()))
    monkeypatch.setattr(sys, 'stdin', SimpleNamespace(buffer=io.BytesIO(b'{}')))
    probe.main()
    output = capsys.readouterr().out
    assert secret not in output
    assert json.loads(output)['code'] == public_code


def test_over_budget_frame_is_rejected_before_expensive_record_conversion(probe):
    class HugeFrame:
        def __len__(self): return probe.MAX_PRODUCTS + 1
        def to_dict(self, **_): pytest.fail('unbounded conversion')
    with pytest.raises(ValueError, match='catalog_budget'):
        probe._rows(HugeFrame())
