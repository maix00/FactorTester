"""Reproduce frozen descriptive cohort rules through existing Alpha and Job paths.

Uses v15's two FOF groups, without rerunning daily-rank smoke or contacting a
service. Original clocks, unknown eligibility and unverified fees remain intact.
"""
import argparse
from dataclasses import asdict
from datetime import timedelta,timezone
import csv
import hashlib
import json
from pathlib import Path
import resource
import subprocess
import sys
import time
from tests.benchmarks.fund_snapshot_fixture import export_reader
from tests.benchmarks.verify_fund_fee_snapshot import configure,sha
from tests.benchmarks.peer_window_factors import peer_metrics,authored_source


def verify(handoff_path,provider_root,state):
    started=time.perf_counter();h=json.loads(handoff_path.read_bytes());handoff_hash=sha(handoff_path)
    if h['handoff_version']!=15:raise ValueError('explicit verified v15 cohort required')
    snapshot=Path(h['snapshot_root']);receipt_path=snapshot/'snapshot_receipt.json'
    if sha(receipt_path)!=h['source_receipt_sha256']:raise ValueError('source receipt differs')
    receipt=json.loads(receipt_path.read_bytes());files={name:sha(snapshot/name)for name in receipt['files']}
    if files!=receipt['files']:raise ValueError('source bytes differ')
    evidence=dict(h['verification_evidence'])
    if any(sha(p)!=v for p,v in evidence.items()):raise ValueError('handoff evidence differs')
    version=provider_root/'out/research/screening/versions'/h['main_candidate_version'];manifest=json.loads((version/'manifest.json').read_bytes())
    def source(name):
        p=version/name
        if sha(p)!=manifest['files'][name]:raise ValueError('frozen reference differs')
        evidence[str(p)]=manifest['files'][name];return p
    export=state.with_name(state.name+'-provider')
    if state.exists():raise ValueError('fresh owned state required')
    pin=export_reader(provider_root,h['source_code_commit'],export);configure(state,export)
    def offline(event,args):
        if event=='socket.connect':raise RuntimeError('local rule fixture forbids network')
    sys.addaudithook(offline)
    import numpy as np
    from traderesearch_data.bundles import parse_bundle_manifest,bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.research.columns import ResearchColumn,read_column,aware,digest
    from sources import registry
    from sources.research import resolve
    from src.scrape.fund_data.bundle.adapter import open_snapshot
    from tests.benchmarks.verify_fund_fip_groups import group_scope
    from tests.benchmarks.verify_declared_research_job import factor_payload,execute_local_fixture
    from server.jobs.factor_analysis.research_columns import evaluate_columns
    from server.jobs.repository.sqlite import JobRepository
    from alpha.factor import ColumnRef
    bundle=parse_bundle_manifest(json.loads((snapshot/'bundle.json').read_bytes()))
    installation=BundleInstallation('isolated-local-probe','mac-native-probe','descriptive-peer-probe',bundle.bundle_id,
        bundle.version,bundle_content_fingerprint(bundle),'acceptance-fixture')
    inventory=state/'inventory/fund';inventory.mkdir(parents=True)
    (inventory/'bundle.json').write_bytes((snapshot/'bundle.json').read_bytes())
    (inventory/'research-installation.json').write_text(json.dumps(dict(installation=asdict(installation),snapshot_id=receipt['snapshot_id'],
        content_revision=receipt['content_revision'],snapshot_root=str(snapshot),reader_integration='fund_columns')))
    registry.installed_bundles(refresh=True);reader=open_snapshot(snapshot)
    asof=(aware(receipt['materialized_at'])+timedelta(seconds=1)).astimezone(timezone.utc).isoformat()
    all_rows=json.loads(source('latest_share_observations.json').read_bytes());groups=[];frontend=[]
    for key in ('original','c800'):
        summary=(json.loads(source('latest_cross_border_peer_groups.json').read_bytes())['fof'] if key=='original'
            else json.loads(source('latest_fof_c800_group.json').read_bytes()))
        codes=set(summary['own_recorded_dates_excluded_from_common']);rows=sorted((r for r in all_rows if r['code']in codes),key=lambda r:r['code'])
        products=group_scope(rows,summary,size=4);dates=summary['common_NAV_dates']
        if len(dates)!=64:raise ValueError('complete frozen 64-endpoint source window required')
        selection=ResearchColumn(installation,'nav','unit_nav',receipt['snapshot_id'],receipt['content_revision'],products,'observed_after_capture',asof,dates[0],dates[-1])
        data=read_column(*resolve(selection,owner=installation.owner),selection)
        nav={(r['product_ref'],r['economic_date']):r for r in data['rows']}
        if set(nav)!={(p,d)for p in products for d in dates}:raise ValueError('complete peer input required, no partial denominator')
        action_receipts=[]
        for row in rows:
            p=row['product_ref']
            actions=reader.read('cash',mode='observed_retrospective',product_ref=p,start=dates[0],end=dates[-1])
            if any(r['economic_date']>dates[0] for r in actions['rows']):raise ValueError('level normalization not valid for this action-bearing interval')
            action_receipts.append(actions['read_receipt'])
            for day in dates:
                if nav[p,day]['unit_nav'] is None or nav[p,day]['unit_nav']<=0:raise ValueError('positive complete source NAV required')
            for previous,current in zip(dates,dates[1:]):
                reported=nav[p,current]['provider_daily_return_pct']
                if reported is None or abs(nav[p,current]['unit_nav']/nav[p,previous]['unit_nav']-1-reported/100)>0.00015:
                    raise ValueError('source growth reconciliation failed')
        config={'schema_version':1,'window':{'start':dates[0],'end':dates[-1],'endpoints':64,'anchor':'frozen_interval_start'},
            'products':list(products),'quantile':{'q':0.2,'method':'linear','complete_count':4},
            'retain':{'return_above_peer_mean':True,'drawdown_at_least_group_median':True},
            'exclude':{'return_below_q20':True,'return_below_peer_mean':True},'otherwise':'watch',
            'decision_codes':{'1':'retain','0':'watch','-1':'exclude'},'availability_mode':'observed_after_capture'}
        expressions=peer_metrics(ColumnRef(selection),64,4,q=config['quantile']['q'])
        outputs=evaluate_columns([data],list(expressions.values()));result=dict(zip(expressions,outputs,strict=True))
        references={r['product_ref']:json.loads(source('series/'+r['series_key']+'.json').read_bytes())for r in rows}
        for p in products:
            if references[p]['dates']!=dates:raise ValueError('source wealth calendar differs')
            np.testing.assert_allclose(result['wealth'][p],references[p]['fund'],rtol=0,atol=2e-12)
            np.testing.assert_allclose(result['peer_return'][p],np.asarray(references[p]['benchmark'])-1,rtol=0,atol=2e-12)
        comparisons=[]
        for row in rows:
            p=row['product_ref'];expected=row['metrics'];actual={m:float(values[p].iloc[-1])for m,values in result.items()}
            for name in ('return_value','drawdown','peer_return','peer_relative_return_difference'):
                np.testing.assert_allclose(actual[name],expected[name],rtol=0,atol=2e-12)
            np.testing.assert_allclose(actual['q20'],summary['q20'],rtol=0,atol=2e-12)
            np.testing.assert_allclose(actual['median_drawdown'],summary['median_drawdown'],rtol=0,atol=2e-12)
            status=config['decision_codes'][str(int(actual['decision']))]
            if status!=row['status']:raise ValueError('actual descriptive status differs from source')
            comparisons.append({'product_ref':p,'expected_metrics':{k:expected[k]for k in ('return_value','drawdown','peer_return','peer_relative_return_difference')},
                'actual':actual,'expected_status':row['status'],'actual_status':status})
        jobs=[]
        for metric,values in result.items():
            family,code=authored_source(selection,metric,window=64,count=4)
            payload=factor_payload(selection,state,family_alias=family,source_code=code)
            job,reopened=execute_local_fixture(payload,state,job_id='peer-'+key+'-'+metric)
            if reopened.result_summary['finite_values']!=256 or reopened.result_summary['orders']!=0:raise ValueError('ordinary metric Job differs')
            artifacts=[];seen=False
            for artifact in JobRepository().list_artifacts(job_id=job.job_id,owner=installation.owner):
                path=state/'artifacts'/artifact['relative_path']
                if sha(path)!=artifact['content_hash']:raise ValueError('retained artifact changed')
                artifacts.append({'name':artifact['name'],'sha256':sha(path),'bytes':path.stat().st_size})
                if artifact['name']=='factor_series_data':
                    saved=json.loads(path.read_bytes());series=saved.get('series',saved.get('factor_series',{}).get('series',[]))
                    for item in series:
                        if item['dates']!=dates:raise ValueError('retained metric calendar differs')
                        np.testing.assert_allclose(item['values'],values[item['product']],rtol=0,atol=2e-12)
                    frontend.append({'result':{'series':series},'job_spec':{'input_kind':'research_columns'}});seen=True
            if not seen:raise ValueError('explicit metric output artifact absent')
            jobs.append({'metric':metric,'job_id':job.job_id,'job_spec_hash':job.job_spec_hash,'artifacts':artifacts})
        groups.append({'source_group':summary['policy_version'],'configuration':config,'configuration_sha256':digest(config),
            'column_ref':selection.ref,'selected_rows_sha256':data['selected_rows_sha256'],'source_action_receipts':action_receipts,
            'source_q20':summary['q20'],'source_median_drawdown':summary['median_drawdown'],'comparisons':comparisons,'jobs':jobs})
    (state/'frontend-input.json').write_text(json.dumps(frontend))
    ui=subprocess.run(['node',str(Path(__file__).with_name('verify_fund_result_model.mjs')),str(state/'frontend-input.json'),
        json.dumps({'groups':16,'series':4,'points':64})],check=True,capture_output=True,text=True)
    if files!={p:sha(snapshot/p)for p in files} or pin!={p:sha(export/p)for p in pin} or any(sha(p)!=v for p,v in evidence.items())or sha(handoff_path)!=handoff_hash:raise ValueError('readonly source/evidence changed')
    receipt_out={'status':'passed','source_code_revision':h['source_code_commit'],'snapshot_id':receipt['snapshot_id'],
        'source_receipt_sha256':sha(receipt_path),'handoff_sha256':handoff_hash,'as_of':asof,'groups':groups,'frontend_model':json.loads(ui.stdout),
        'actual_common_window_wealth_metrics_and_statuses_reproduced':True,'native_rust_only':True,'new_operator_or_engine':False,
        'recorded_action_free_window_only':True,'cash_splits_generalized':False,'cash_clock_source_limitation_unchanged':True,
        'historical_eligibility_verified':False,'lookthrough_verified':False,'paid_costs_verified':False,'predictive_validity_claimed':False,
        'local_identity_fixture':True,'keycloak_tested':False,'amqp_tested':False,'couchdb_tested':False,'rendered_browser':False,
        'orders':0,'production_registered':False,'source_unchanged':True,'elapsed_seconds':time.perf_counter()-started,
        'peak_rss_bytes':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin'else 1024)}
    (state/'receipt.json').write_text(json.dumps(receipt_out,indent=2)+'\n');return receipt_out


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('handoff','provider-root','state'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();print(json.dumps(verify(a.handoff.resolve(),a.provider_root.resolve(),a.state.resolve()),indent=2))
