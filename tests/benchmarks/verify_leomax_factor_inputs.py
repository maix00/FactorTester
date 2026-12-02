"""Non-trading real T/TL causal source import and two native factor paths."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile

START = 1704159060000000000  # 2024-01-02 09:31 Asia/Shanghai
END = START + 29 * 60_000_000_000
SUPPLEMENT_SHA = '0bf021a919f148a91986cfd18088daabcccd1e31b8571aed697dbc36c72495e0'
EXPECTED_MARKET_SHA = '8fd6da431652d30364796169ff6ad4708702f7a48cabe3e1774f4892199b3410'
COMPAT_SHA = '866422e7db7b4497c8ab9894dadfad5e840a4505a1ddaea904e780147b7bec93'
CATALOG_SHA = '419d6cb51d0950c4a4de58ceae4360c2eead8a8b1b86162c00a219df2ddf5aba'


def verify_fixture_mounts(text: str) -> dict:
    mounts={}
    for line in text.splitlines():
        left,_,right=line.partition(' - ')
        fields=left.split();types=right.split()
        if len(fields)>=6 and types:
            mounts[fields[4]]=(set(fields[5].split(',')),types[0])
    if ('ro' not in mounts.get('/',(set(),''))[0]
            or 'ro' not in mounts.get('/shared-cache',(set(),''))[0]
            or 'rw' not in mounts.get('/tmp',(set(),''))[0]
            or mounts.get('/tmp',(set(),''))[1]!='tmpfs'):
        raise ValueError('readonly root/source and writable tmpfs scratch mounts required')
    return {'root_readonly':True,'market_readonly':True,'scratch':'/tmp','scratch_tmpfs_rw':True}


@contextmanager
def bounded_input_cache(root: Path, *, scratch_root: Path=Path('/tmp')):
    from traderesearch_data.shared_cache import host_input_cache,CacheScope
    root=Path(root).resolve()
    if root==scratch_root.resolve() or not root.is_relative_to(scratch_root.resolve()):
        raise ValueError('fixture cache must be a private child of writable scratch')
    values={'TR_SHARED_DATA_CACHE_ROOT':str(root),'TR_SHARED_DATA_CACHE_BYTES':str(8*1024**2),
            'TR_SHARED_DATA_ENTRY_BYTES':str(1024**2),'TR_DATA_QUERY_CONCURRENCY':'1',
            'TR_DATA_HOST_ROLE':'server','TR_DATA_CACHE_AUTHORITY':'leomax-isolated',
            'TR_DATA_OWNER_REF':'acceptance','TR_DATA_DEVICE_REF':'leomax-isolated'}
    previous={k:os.environ.get(k) for k in values}
    try:
        os.environ.update(values)
        root.mkdir(parents=False,exist_ok=False,mode=0o700)
        probe=root/'write-test'
        with probe.open('xb') as stream:stream.write(b'fixture scratch writable')
        probe.unlink()
        cache=host_input_cache(expected_role='server')
        scope=CacheScope('server','leomax-isolated','acceptance','leomax-isolated')
        if (cache.base.resolve()!=root or cache.root.name!=scope.key or cache.max_bytes!=8*1024**2
                or cache.max_entry_bytes!=1024**2 or cache.consumers!=1):
            raise ValueError('actual fixture cache policy/scope differs')
        receipt={'root':str(root),'scope':{'role':scope.role,'authority':scope.authority,'owner':scope.owner,'device':scope.device},
                 'max_arrow_bytes':cache.max_bytes,'max_entry_bytes':cache.max_entry_bytes,'consumers':cache.consumers,
                 'write_probe_passed':True,'original_source_used_as_cache':False}
        yield receipt
        receipt['retained_arrow_bytes']=sum(p.stat().st_size for p in root.rglob('*.arrow'))
        receipt['total_cache_file_bytes']=sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
        if receipt['retained_arrow_bytes']>cache.max_bytes:
            raise ValueError('fixture cache exceeds configured Arrow budget')
    finally:
        for key,value in previous.items():
            if value is None:os.environ.pop(key,None)
            else:os.environ[key]=value


def file_snapshot(path):
    before = path.stat()
    with path.open('rb') as stream: digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    after = path.stat()
    sig = lambda s: (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    if sig(before) != sig(after): raise ValueError('source changed during full hash')
    return {'bytes':before.st_size,'sha256':digest,'signature':list(sig(before))}


def check_causal_prefix(path):
    import numpy as np
    import pyarrow.parquet as pq
    from alpha.algo import roll_ratio_factors
    frame = pq.read_table(path,columns=['PRODUCT','STARTDATE','ENDDATE','BACKWARD_BASE_DATE','BACKWARD_FACTOR','END_CLOSE','PREV_CLOSE'],filters=[('PRODUCT','in',['T.CFE','TL.CFE'])],use_threads=False).to_pandas()
    result = {}
    for name in ('T.CFE','TL.CFE'):
        group = frame[frame.PRODUCT.eq(name)]
        active = group[group.STARTDATE.le('2024-01-02') & group.ENDDATE.ge('2024-01-02')]
        if len(active) != 1: raise ValueError('ambiguous causal adjustment interval')
        base = active.BACKWARD_BASE_DATE.iloc[0]
        chain = group[group.BACKWARD_BASE_DATE.eq(base) & group.STARTDATE.le('2024-01-02')].sort_values('STARTDATE')
        old = np.ascontiguousarray(chain.END_CLOSE,dtype=np.float64)
        new = np.ascontiguousarray(chain.PREV_CLOSE,dtype=np.float64)
        computed = roll_ratio_factors(old,new)[1]
        poisoned = old.copy(); poisoned[-1] *= 1.1
        if (not np.allclose(chain.BACKWARD_FACTOR,computed,rtol=1e-10,atol=0)
                or not np.array_equal(computed,roll_ratio_factors(poisoned,new)[1])):
            raise ValueError('source causal factor differs from GenerateMain Rust prefix or uses future end close')
        result[name] = {'prefix_segments':len(chain),'anchor':str(base),'rust_prefix_matches':True,
                        'future_current_segment_close_invariant':True}
    return result


def run(root: Path, output: Path, catalog_module, *, expected_sources: dict | None = None):
    from alpha.factor import ColumnRef
    from nautilus_trader import _libnautilus as native
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig, LoggerConfig
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import Venue, Currency, Money, OmsType, AccountType
    from server.services.nautilus_bridge.catalog import stage_signal_minute_catalog
    from sources.LocalCNFutures.minute_compat import iter_contract_minute_bars, layout as physical_layout
    from server.services.nautilus_bridge.replay.catalog_replay import SignalReplayInput, _load_input, replay_catalog_batches
    from server.services.nautilus_bridge.replay.factor_planning import _compile_frozen_roots
    from server.services.nautilus_bridge.replay.factor_precompute import precompute_factor_series
    from tools.data.types.time_freq import DataFreq
    from sources.registry import installed_bundles
    from traderesearch_data.bundles import bundle_content_fingerprint
    from traderesearch_data.nautilus import ContinuousAdjustmentPolicy
    paths = ['derived_artifacts/LocalCNFutures/roller_info.parquet'] + [f'sources/LocalCNFutures/main_mink/{s}.CFE.parquet' for s in ('T','TL')] + [f'sources/LocalCNFutures/data_mink_product/CFFEX_F_{s}_2403.parquet' for s in ('T','TL')]
    if sum((root/p).stat().st_size for p in paths) > 64*1024**2: raise ValueError('selected full-file hash budget exceeded')
    for p in paths:
        if not (root/p).resolve(strict=True).is_relative_to(root.resolve()):
            raise ValueError('selected market path escapes reviewed root')
    snapshots = {p:file_snapshot(root/p) for p in paths}
    if expected_sources is not None:
        if set(expected_sources) != set(paths): raise ValueError('reviewed source set changed')
        for path,expected in expected_sources.items():
            with (root/path).open('rb') as stream:
                stream.seek(-8,2); size=int.from_bytes(stream.read(4),'little')
                if not 0<size<=8*1024**2:raise ValueError('invalid reviewed footer size')
                stream.seek(-8-size,2); footer=hashlib.sha256(stream.read(size)).hexdigest()
            if (snapshots[path]['bytes']!=expected['bytes'] or footer!=expected['footer_sha256']
                    or (expected['file_sha256'] and snapshots[path]['sha256']!=expected['file_sha256'])):
                raise ValueError('source drift since actual LeoMax market audit')
    causal = check_causal_prefix(root/paths[0])
    bundle, = (b for b in installed_bundles() if b.bundle_id=='Local')
    fingerprint = bundle_content_fingerprint(bundle)
    if fingerprint != 'sha256:199d45d7b34b720dea4a1046e5408ff2582274f3cd5e553e5c11904b7afc8d9b': raise ValueError('Local Bundle manifest drift')
    backward = catalog_module._backward_adjustments({'T.CFE','TL.CFE'})
    opened = {};physical_layouts = {}
    for symbol in ('T','TL'):
        product = f'Product/Futures/ContinuousSeries/_products/{symbol}.CFE::primary_causal_back_adjusted'
        source = root/f'sources/LocalCNFutures/main_mink/{symbol}.CFE.parquet'
        selection = {'source_path':str(source),'series_ref':product,'price_basis':'causal_back_adjusted','backing_product_name':f'{symbol}.CFE'}
        bars = list(catalog_module._iter_signal_bars(selection,start_ns=START,end_ns=END,backward_factors=backward))
        physical_path=root/f'sources/LocalCNFutures/data_mink_product/CFFEX_F_{symbol}_2403.parquet'
        physical_layouts[symbol]=physical_layout(physical_path,contract_uid=f'CFFEX|F|{symbol}|2403')
        physical = list(iter_contract_minute_bars(physical_path,contract_uid=f'CFFEX|F|{symbol}|2403',start_ns=START,end_ns=END,batch_size=64))
        if len(bars)!=30 or len(physical)!=30 or [b.clock.interval_end_ns for b in bars] != list(range(START,END+1,60_000_000_000)): raise ValueError('real window has missing/duplicate/wrong-time rows')
        intervals = backward[f'{symbol}.CFE'][f'CFFEX|F|{symbol}|2403'][1]
        factors = [row[2] for row in intervals if row[0] <= datetime(2024,1,2).date() <= row[1]]
        if len(factors)!=1: raise ValueError('causal factor is not uniquely resolved')
        for signal,raw in zip(bars,physical,strict=True):
            if signal.contract_uid!=raw.contract_uid or raw.contract_uid!=f'CFFEX|F|{symbol}|2403': raise ValueError('continuous-to-physical identity mismatch')
            for field in ('open','high','low','close'):
                if abs(getattr(signal,field)-getattr(raw,field)*factors[0]) > Decimal('.000000001'): raise ValueError('causal signal differs from physical price and source factor')
        folder = output/symbol
        receipt = stage_signal_minute_catalog(source,folder,signal_product_ref=product,series_ref=product,price_basis='causal_back_adjusted',bars=iter(bars),max_bars=30,batch_bars=16,bundle_id='Local',bundle_version=bundle.version,bundle_fingerprint=fingerprint,member_id='LocalCNFuturesMIN1',source_manager_id='leomax-isolated',source_node_id='leomax-isolated',source_installation_ref='readonly-factor-probe',adjustment_policy=ContinuousAdjustmentPolicy.causal())
        opened[product] = _load_input(SignalReplayInput(folder,product))
    products = list(opened)
    rows = list(opened.values())
    def engine():
        e=BacktestEngine(config=BacktestEngineConfig(bypass_logging=True,logging=LoggerConfig(bypass_logging=True),run_analysis=False))
        e.add_venue(venue=Venue('CFFEX'),oms_type=OmsType.NETTING,account_type=AccountType.CASH,base_currency=Currency.from_str('CNY'),starting_balances=[Money.from_str('1 CNY')],fee_model=MakerTakerFeeModel(maker_rate=Decimal(0),taker_rate=Decimal(0)))
        for row in rows:e.add_instrument(row[3])
        return e
    traces,stats = {},{}
    for mode in ('incremental','precomputed'):
        spec,_ = _compile_frozen_roots({'signal':ColumnRef('CLOSE').rolling(3).mean()},tuple(products),None,source_freq=DataFreq.MIN1,factor_mode=mode)
        pre = precompute_factor_series(factor_mode=mode,build_engine=engine,spec=spec,products=products,signal_bar_types=[r[2]['bar_type'] for r in rows],session_calendar=None,bar_subscription_params_json='[]',bar_input_streams_json='null',opened=opened,replay_rows=rows,input_cap=60,max_rows=60,query_memory_limit_bytes=64*1024**2,input_transport='catalog',batch_minutes=3,max_batch_bars=64,additional_catalogs=())
        e=engine();trace=output/(mode+'.jsonl')
        try:
            runtime=native.attach_factor_family(engine=e,plan_json=json.dumps(spec),products=products,bar_types=[r[2]['bar_type'] for r in rows],consumers_json=json.dumps([{'strategy_id':'non-trading-observer','signal_output':0,'trading_start_ns':END+10**9,'rule':{'kind':'threshold','entry':1.,'exit':0.,'side_mode':'long_only'}}]),trace_path=str(trace),precomputed=pre.series)
            replay = replay_catalog_batches(e,rows,max_input_bars=60,batch_minutes=3,query_memory_limit_bytes=64*1024**2,max_batch_bars=64)
            runtime.ensure_success()
            if len(e.generate_orders_report()) != 0: raise ValueError('non-trading factor fixture unexpectedly emitted orders')
            if replay['bars'] != 60 or runtime.slice_count!=30: raise ValueError('native factor replay incomplete')
            stats[mode]={'bars':replay['bars'],'factor_slices':runtime.slice_count,'precompute_passes':pre.passes,'orders':0}
        finally:e.dispose()
        traces[mode]=trace.read_bytes()
    if traces['incremental']!=traces['precomputed']:raise ValueError('native precomputed and incremental traces differ')
    records=[json.loads(line) for line in traces['incremental'].splitlines()]
    if len(records)!=30 or any(v is not None for row in records[:2] for v in row['values']) or any(v is None for row in records[2:] for v in row['values']):
        raise ValueError('default three-bar window did not retain expected initial NaN outputs')
    if any(file_snapshot(root/p)!=value for p,value in snapshots.items()):raise ValueError('source changed across two factor paths')
    return {'kind':'real-local-T-TL-non-trading-factor-parity','window_utc':['2024-01-02T01:31:00Z','2024-01-02T02:00:00Z'],'source_files':snapshots,'bundle_fingerprint':fingerprint,'physical_source_layouts':physical_layouts,'causal_source_verification':causal,'source_causal_column_reused':True,'realtime_adjustment_operator_tested':False,'factor_calculation':'Alpha Rust via Nautilus native actor/precompute','modes':stats,'trace_sha256':hashlib.sha256(traces['incremental']).hexdigest(),'traces_equal':True,'default_window_nan_first_two':True,'trading_qualified':False,'couchdb_or_broker_tested':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,required=True);parser.add_argument('--receipt',type=Path,required=True);args=parser.parse_args()
    folder=Path(__file__).resolve().parent
    for name,expected in [('nautilus_catalog.py',CATALOG_SHA),('minute_compat.py',COMPAT_SHA),('public-metadata.json',SUPPLEMENT_SHA),('expected-market.json',EXPECTED_MARKET_SHA)]:
        if file_snapshot(folder/name)['sha256']!=expected:raise ValueError('reviewed auxiliary payload checksum mismatch')
    os.environ['GTHT_SOURCE_DATA_DIR_LOCALCNFUTURES']=str(args.root/'sources/LocalCNFutures')
    os.environ['GTHT_ARTIFACT_DIR_LOCALCNFUTURES']=str(args.root/'derived_artifacts/LocalCNFutures')
    from tests.benchmarks.verify_execution_io import verify_runtime,cgroup_snapshot,verify_cgroup
    runtime=verify_runtime(json.loads(args.receipt.read_text()));before=cgroup_snapshot();verify_cgroup(before,before)
    compat_name='sources.LocalCNFutures.minute_compat';compat_spec=importlib.util.spec_from_file_location(compat_name,folder/'minute_compat.py');compat_module=importlib.util.module_from_spec(compat_spec);sys.modules[compat_name]=compat_module;compat_spec.loader.exec_module(compat_module)
    name='sources.LocalCNFutures.nautilus_catalog';spec=importlib.util.spec_from_file_location(name,folder/'nautilus_catalog.py');module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module)
    mounts=verify_fixture_mounts(Path('/proc/self/mountinfo').read_text())
    with tempfile.TemporaryDirectory(prefix='tr-real-factor-',dir='/tmp') as temp:
        with bounded_input_cache(Path(temp)/'columnar-cache') as cache:
            result=run(args.root,Path(temp),module,expected_sources=json.loads((folder/'expected-market.json').read_text()))
    cache['temporary_removed']=not Path(temp).exists()
    print(json.dumps({'runtime':runtime,'factor_probe':result,'cache':cache,'mounts':mounts,'payload':{'minute_compat_sha256':COMPAT_SHA,'source_catalog_sha256':CATALOG_SHA,'public_metadata_sha256':SUPPLEMENT_SHA,'expected_market_sha256':EXPECTED_MARKET_SHA,'metadata_used_for_orders':False},'cgroup':verify_cgroup(before,cgroup_snapshot())},indent=2))


if __name__=='__main__':main()
