from dataclasses import replace
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sources.LocalCNFutures import execution_inventory as inventory
from traderesearch_data.bundles import ProductBinding, bundle_content_fingerprint, parse_bundle_manifest
from traderesearch_data.execution import BundleInstallation, offer_from_dict


@pytest.fixture
def installed():
    bundle = parse_bundle_manifest(json.loads((Path(__file__).parents[2] / 'sources/Local/bundle.json').read_text()))
    return bundle, BundleInstallation('manager', 'node-a', 'local-1', bundle.bundle_id,
        bundle.version, bundle_content_fingerprint(bundle), 'platform')


def write_contract(root, uid='CFFEX|F|T|2403', *, stats=True, timestamps=None, rows_per_group=1):
    times = timestamps or [1704153600000, 1704153660000, 1704153720000]
    data = {key: [1.0] * len(times) for key, _ in inventory.CONTRACT_MIN1.required_data_columns}
    data.update(instrument_id=[uid.split('|')[2]+uid.split('|')[3]]*len(times),unique_instrument_id=[uid]*len(times),trade_timestamp=pa.array(times, type=pa.int64()), trade_time=['wall-clock'] * len(times),
                trading_day=['2024-01-02'] * len(times))
    path = inventory.resolve_contract_parquet_path(root, uid)
    pq.write_table(pa.table(data), path, row_group_size=rows_per_group, write_statistics=stats)
    return path


def probe(installed, root, *bindings, **kwargs):
    bundle, installation = installed
    return inventory.inventory_contract_bars(bundle=bundle, installation=installation,
        bindings=bindings or (ProductBinding('product/T2403', inventory.CONTRACT_MIN1.member_key, 'CFFEX|F|T|2403'),),
        data_root=root, **kwargs)


def test_real_footer_probe_preserves_identity_semantics_and_does_not_read_prices(installed, tmp_path, monkeypatch):
    write_contract(tmp_path)
    monkeypatch.setattr(pq.ParquetFile, 'read', lambda *a, **k: pytest.fail('table read'))
    monkeypatch.setattr(pq.ParquetFile, 'iter_batches', lambda *a, **k: pytest.fail('batch read'))
    result = probe(installed, tmp_path)
    assert result['counts'] == {'candidate': 1}
    offer, = map(offer_from_dict, result['offers'])
    assert offer.coverage_start_ns == 1704153600000000000
    assert offer.coverage_end_ns == 1704153720000000000
    assert offer.product_ref == 'product/T2403'
    assert offer.time_semantics == inventory.CONTRACT_MIN1.bar_time_semantics
    assert result['runtime_adapters'][offer.source_ref]['clock_policy'] == inventory.CONTRACT_MIN1.clock_policy
    assert result['records'][0]['rows'] == 3
    assert result['coverage_validation'] == 'footer_bounds_only'
    assert not result['trading_rules_validated'] and not result['applied']
    other = probe((installed[0], replace(installed[1], node_id='node-b')), tmp_path)
    assert other['records'][0]['source_ref'] != offer.source_ref


@pytest.mark.parametrize('changes,reason', [
    ({'stats': False}, 'unknown_timestamp_bounds'),
    ({'timestamps': [1704153600]}, 'timestamp_outside_declared_ms_range'),
    ({'timestamps': [None]}, 'unknown_timestamp_bounds'),
])
def test_unknown_stats_and_wrong_clock_do_not_become_available(installed, tmp_path, changes, reason):
    write_contract(tmp_path, **changes)
    result = probe(installed, tmp_path)
    assert result['offers'] == [] and result['runtime_adapters'] == {}
    assert result['records'][0]['reason'] == reason


def test_missing_and_escaped_files_remain_explicit_without_deletion(installed, tmp_path):
    result = probe(installed, tmp_path)
    assert result['counts'] == {'missing': 1}
    outside = tmp_path.parent / 'outside.parquet'
    outside.write_bytes(b'private')
    inventory.resolve_contract_parquet_path(tmp_path, 'CFFEX|F|T|2403').symlink_to(outside)
    result = probe(installed, tmp_path)
    assert result['records'][0]['reason'] == 'path_outside_source_root'
    assert outside.read_bytes() == b'private'


def test_inventory_reviews_only_explicit_products_and_never_applies_candidates(installed, tmp_path, monkeypatch):
    selected = write_contract(tmp_path)
    unselected = write_contract(tmp_path, uid='CFFEX|F|TL|2403')
    descriptor = tmp_path / 'node.json'
    descriptor.write_text('{"offers":[],"runtime_adapters":{}}')
    before = {p.name: p.read_bytes() for p in (selected, unselected, descriptor)}
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'glob', lambda *_a, **_k: pytest.fail('inventory must not list products'))
        patch.setattr(Path, 'rglob', lambda *_a, **_k: pytest.fail('inventory must not scan products'))
        result = probe(installed, tmp_path)
    assert result['counts'] == {'candidate': 1}
    assert len(result['offers']) == 1
    assert result['records'][0]['source_product_ref'] == 'CFFEX|F|T|2403'
    assert result['dry_run'] is True and result['applied'] is False
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before


def test_limits_reject_rows_and_footer_before_parsing(installed, tmp_path, monkeypatch):
    write_contract(tmp_path)
    assert probe(installed, tmp_path, max_row_groups=1)['records'][0]['reason'] == 'row_group_budget_exceeded'
    monkeypatch.setattr(inventory, '_metadata', lambda *a: pytest.fail('must not parse over-budget footer'))
    assert probe(installed, tmp_path, max_footer_bytes=1)['records'][0]['reason'] == 'footer_budget_exceeded'


def test_invalid_metadata_is_charged_against_aggregate_budget(installed, tmp_path, monkeypatch):
    path = write_contract(tmp_path)
    path2 = write_contract(tmp_path, uid='CFFEX|F|TL|2403')
    footer_size = int.from_bytes(path.read_bytes()[-8:-4], 'little')
    calls = []
    def malformed(stream):
        calls.append(stream.name)
        raise ValueError('malformed metadata')
    monkeypatch.setattr(inventory, '_metadata', malformed)
    result = probe(installed, tmp_path,
        ProductBinding('T', inventory.CONTRACT_MIN1.member_key, 'CFFEX|F|T|2403'),
        ProductBinding('TL', inventory.CONTRACT_MIN1.member_key, 'CFFEX|F|TL|2403'),
        max_footer_bytes=footer_size)
    assert len(calls) == 1
    assert result['records'][1]['reason'] == 'footer_budget_exceeded'
    assert result['footer_bytes'] == footer_size
    assert path2.exists()


def test_binding_or_bundle_mismatch_is_not_silently_repaired(installed, tmp_path):
    binding = ProductBinding('T', inventory.CONTRACT_MIN1.member_key, 'CFFEX|F|T|2403')
    with pytest.raises(ValueError, match='duplicate'):
        probe(installed, tmp_path, binding, binding)
    with pytest.raises(ValueError, match='Bundle manifest'):
        probe((installed[0], replace(installed[1], bundle_version='foreign')), tmp_path)
    with pytest.raises(ValueError, match='unsupported'):
        probe(installed, tmp_path, replace(binding, member_id='LocalCNFuturesContractDAY1'))


def test_owned_preparation_emits_real_legacy_metadata_without_copying_data(installed,tmp_path):
    from dataclasses import asdict
    from scripts.server.prepare_execution_node import prepare
    from traderesearch_data.execution import ServiceDeployment
    bundle,installation=installed
    data=tmp_path/'readonly-data';data.mkdir();path=write_contract(data)
    before=path.read_bytes()
    inputs=tmp_path/'inputs';inputs.mkdir()
    target=inputs/'target.json';target.write_text(json.dumps(asdict(ServiceDeployment(installation.authority,installation.node_id,'tests','reviewed-build',('backtest',)))))
    bundle_path=inputs/'bundle.json';bundle_path.write_bytes((Path(__file__).parents[2]/'sources/Local/bundle.json').read_bytes())
    installation_path=inputs/'installation.json';installation_path.write_text(json.dumps(asdict(installation)))
    bindings=inputs/'bindings.json';bindings.write_text(json.dumps([{'product_ref':'T2403.CFE','member_id':inventory.CONTRACT_MIN1.member_key,'source_product_ref':'CFFEX|F|T|2403'}]))
    result=prepare(target_path=target,bundle_path=bundle_path,installation_path=installation_path,bindings_path=bindings,member_id=inventory.CONTRACT_MIN1.member_key,data_root=data,output=tmp_path/'prepared')
    assert result['descriptor_written']and not result['registered']and not result['data_copied']
    report=json.loads((tmp_path/'prepared/inventory.json').read_bytes())
    assert report['records'][0]['identity_profile']=='legacy_unique_instrument_id'
    assert report['records'][0]['row_identity_validation']=='required_at_read'
    assert json.loads((tmp_path/'prepared/node.json').read_bytes())['market_endpoint']==''
    assert path.read_bytes()==before and list(data.iterdir())==[path]
