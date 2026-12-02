"""Read v14's two independent FIP scopes through existing local research paths.

Daily source-return ordinal ranks are observation checks, not contract alpha or
reproduction of the source screener's total-return/retention decisions.
"""
from dataclasses import asdict
from datetime import timedelta,timezone
import argparse
import csv
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
from tests.benchmarks.fund_snapshot_fixture import export_reader,cash_clock_difference
from tests.benchmarks.verify_fund_fee_snapshot import configure,sha


def group_scope(rows,summary):
    products=tuple(row['product_ref']for row in rows)
    if len(products)!=5 or len(set(products))!=5 or summary['denominator']!=5 or summary['complete_members']!=5:
        raise ValueError('complete explicit five-member group required')
    if summary['index_excess_available'] or summary['same_contract_or_risk_certified']:
        raise ValueError('descriptive group promoted to verified risk/contract comparison')
    if any(row['snapshot_id']!=rows[0]['snapshot_id'] or row['as_of']!=summary['as_of'] or row['window_start']!=summary['window_start']for row in rows):
        raise ValueError('mixed group revision/window')
    return products


def verify(handoff_path,provider_root,state):
    started=time.perf_counter();handoff_hash=sha(handoff_path);h=json.loads(handoff_path.read_bytes())
    if h['handoff_version']!=14 or h['mode']!='observed_after_capture':raise ValueError('v14 observed handoff required')
    snapshot=Path(h['snapshot_root']);receipt_path=snapshot/'snapshot_receipt.json'
    if sha(receipt_path)!=h['source_receipt_sha256']:raise ValueError('source receipt differs')
    receipt=json.loads(receipt_path.read_bytes());before={name:sha(snapshot/name)for name in receipt['files']}
    if before!=receipt['files']:raise ValueError('source data checksum differs')
    evidence=dict(h['verification_evidence'])
    if any(sha(p)!=digest for p,digest in evidence.items()):raise ValueError('handoff evidence differs')
    version_root=provider_root/'out/research/screening/versions'/h['main_candidate_version']
    manifest=json.loads((version_root/'manifest.json').read_bytes())
    def source(name):
        p=version_root/name
        if sha(p)!=manifest['files'][name]:raise ValueError('frozen group/series differs')
        evidence[str(p)]=manifest['files'][name];return p
    export=state.with_name(state.name+'-provider')
    if state.exists():raise ValueError('fresh isolated state required')
    pin=export_reader(provider_root,h['source_code_commit'],export);configure(state,export)
    def offline(event,args):
        if event=='socket.connect':raise RuntimeError('local v14 fixture forbids network')
    sys.addaudithook(offline)
    from traderesearch_data.bundles import parse_bundle_manifest,bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.research.columns import ResearchColumn,read_column,aware,digest
    from traderesearch_data.research.catalog import read_catalog
    from sources import registry
    from sources.research import offers,resolve,describe_column
    from src.scrape.fund_data.bundle.adapter import open_snapshot
    bundle=parse_bundle_manifest(json.loads((snapshot/'bundle.json').read_bytes()))
    installation=BundleInstallation('isolated-local-probe','mac-native-probe','fund-v14-fip-probe',bundle.bundle_id,
        bundle.version,bundle_content_fingerprint(bundle),'acceptance-fixture')
    inventory=state/'inventory/fund';inventory.mkdir(parents=True)
    (inventory/'bundle.json').write_bytes((snapshot/'bundle.json').read_bytes())
    (inventory/'research-installation.json').write_text(json.dumps(dict(installation=asdict(installation),snapshot_id=receipt['snapshot_id'],
        content_revision=receipt['content_revision'],snapshot_root=str(snapshot),reader_integration='fund_columns')))
    registry.installed_bundles(refresh=True);listing=offers(installation.owner)
    if len(listing)!=1 or sum(len(m['columns'])for m in listing[0]['members'])!=9:raise ValueError('existing metadata selector coverage differs')
    if 'snapshot_root' in json.dumps(listing):raise ValueError('local path exposed in selector')
    local_asof=(aware(receipt['materialized_at'])+timedelta(seconds=1)).isoformat()
    asof=aware(local_asof).astimezone(timezone.utc).isoformat();reader=open_snapshot(snapshot)
    catalog=read_catalog(bundle,installation,reader,snapshot_id=receipt['snapshot_id'],content_revision=receipt['content_revision'],
        identity_members=('share_identity','portfolio_identity'),relation_members=('rules',))
    if len([r for r in catalog['products']if r['product_ref'].startswith('cn_public_fund_share:')])!=354:raise ValueError('actual share catalog coverage differs')
    columns=[]
    for declaration in h['native_column_bindings']:
        member=next(m for m in bundle.members if m.id==declaration['member_id'])
        products=tuple(p.product_ref for p in bundle.product_bindings if p.member_id==member.id)
        selected=ResearchColumn(installation,member.id,declaration['column_key'],receipt['snapshot_id'],receipt['content_revision'],products,'observed_after_capture',asof)
        loaded=read_column(*resolve(selected,owner=installation.owner),selected)
        if len(loaded['rows'])!=declaration['rows'] or loaded['selected_rows_sha256']!=declaration['selected_rows_sha256']:raise ValueError('frozen numeric input differs: '+selected.column_key)
        columns.append({'member':member.id,'column':selected.column_key,'rows':len(loaded['rows']),'selected_rows_sha256':loaded['selected_rows_sha256'],
            'unit':describe_column(selected,owner=installation.owner)['definition']['unit']})
    if len(columns)!=9:raise ValueError('nine numeric columns required')
    group_results=[];frontend=[];scopes=[]
    from tests.benchmarks.verify_declared_research_job import factor_payload,execute_local_fixture
    from server.jobs.factor_analysis.research_columns import evaluate_columns
    from server.jobs.repository.sqlite import JobRepository
    from alpha.factor import ColumnRef
    for key in ('fip','fip_expansion'):
        summary=json.loads(source('latest_'+key+'_group.json').read_bytes())
        with source('latest_'+key+'_members.csv').open(encoding='utf-8-sig',newline='')as f:rows=list(csv.DictReader(f))
        products=group_scope(rows,summary);scopes.append(set(products))
        lower,upper=(5,15) if key=='fip' else (15,25)
        for row in rows:
            risk=json.loads(row['reported_risk_observation'])
            if (not lower<float(risk['stock_pct'])<=upper or risk['denominator_verified'] is not False
                or risk['eligible_as_typed_factor_input'] is not False):
                raise ValueError('reported stock group boundary/qualification differs')
        if rows[0]['snapshot_id']!=h['snapshot_id']:raise ValueError('group not frozen to v14')
        if key=='fip_expansion' and set(row['code']for row in rows)!=set(h['new_scope']['share_codes']):raise ValueError('new group scope differs')
        dates=None
        for row in rows:
            series=json.loads(source('series/fixed_income_plus_'+row['code']+'.json').read_bytes())
            if dates is None:dates=series['dates']
            if series['dates']!=dates:raise ValueError('source group calendar incomplete')
        if len(dates)!=64 or dates[0]!=summary['window_start'] or dates[-1]!=summary['as_of']:raise ValueError('frozen 64-endpoint interval differs')
        selection=ResearchColumn(installation,'nav','provider_daily_return_pct',receipt['snapshot_id'],receipt['content_revision'],products,'observed_after_capture',asof,dates[0],dates[-1])
        loaded=read_column(*resolve(selection,owner=installation.owner),selection)
        by_date={day:{}for day in dates}
        for row in loaded['rows']:
            if row['economic_date'] not in by_date or row['provider_daily_return_pct'] is None:raise ValueError('unqualified/missing source daily return')
            by_date[row['economic_date']][row['product_ref']]=row['provider_daily_return_pct']
        if any(set(values)!=set(products)for values in by_date.values()):raise ValueError('complete peer denominator required')
        expected={p:[]for p in products}
        for values in by_date.values():
            for rank,p in enumerate(sorted(products,key=lambda p:(-values[p],p)),1):expected[p].append(float(rank))
        ranks=evaluate_columns([loaded],[ColumnRef(selection).cs_ordinal_rank(ascending=False)])[0]
        actual={p:[float(v)for v in ranks[p]]for p in products}
        if actual!=expected:raise ValueError('native independent daily within-group rank differs')
        payload=factor_payload(selection,state);job,reopened=execute_local_fixture(payload,state,job_id='fund-v14-'+key+'-daily-rank')
        if reopened.result_summary['finite_values']!=320 or reopened.result_summary['orders']!=0:raise ValueError('local group Job result differs')
        artifacts=[];seen=False
        for a in JobRepository().list_artifacts(job_id=job.job_id,owner=installation.owner):
            path=state/'artifacts'/a['relative_path']
            if sha(path)!=a['content_hash']:raise ValueError('retained result hash differs')
            artifacts.append({'name':a['name'],'sha256':sha(path),'bytes':path.stat().st_size})
            if a['name']=='factor_series_data':
                saved=json.loads(path.read_bytes());retained=saved.get('series',saved.get('factor_series',{}).get('series',[]))
                if {r['product']:r['values']for r in retained}!=actual or any(r['dates']!=dates for r in retained):raise ValueError('retained result differs from native trace')
                frontend.append({'result':{'series':retained},'job_spec':{'input_kind':'research_columns'}});seen=True
        if not seen:raise ValueError('selected series artifact absent')
        group_results.append(dict(group_version=summary['policy_version'],scope=list(products),window=[dates[0],dates[-1]],dates=64,
            selected_rows_sha256=loaded['selected_rows_sha256'],column_ref=selection.ref,job_id=job.job_id,job_spec_hash=job.job_spec_hash,
            rank_sha256=digest(actual),finite_values=320,reported_stock_range=[lower,upper],reported_risk_denominator_verified=False,artifacts=artifacts))
    if scopes[0]&scopes[1]:raise ValueError('independent old/new group membership overlaps')
    (state/'frontend-input.json').write_text(json.dumps(frontend))
    model=subprocess.run(['node',str(Path(__file__).with_name('verify_fund_result_model.mjs')),str(state/'frontend-input.json'),
        json.dumps({'groups':2,'series':5,'points':64})],check=True,capture_output=True,text=True)
    clock=cash_clock_difference(reader,local_asof);clock.pop('different_rows')
    if sha(handoff_path)!=handoff_hash or before!={p:sha(snapshot/p)for p in before} or pin!={p:sha(export/p)for p in pin} or any(sha(p)!=value for p,value in evidence.items()):raise ValueError('read-only source/evidence changed')
    if h['bond_reference']['canonical_bond_numeric_column_registered']:raise ValueError('quarantined bond reference promoted')
    result=dict(status='passed_with_source_clock_limitation' if not clock['same_rows']else 'passed',handoff_sha256=handoff_hash,
        source_code_revision=h['source_code_commit'],source_reader_sha256=pin,snapshot_id=receipt['snapshot_id'],content_revision=receipt['content_revision'],
        source_receipt_sha256=sha(receipt_path),as_of=asof,shares=354,numeric_columns=columns,group_results=group_results,
        groups_not_mixed=True,bond_reference_quarantined=True,reported_allocation_not_numeric=True,source_files_unchanged=True,
        cash_clock=clock,frontend_model=json.loads(model.stdout),screener_total_return_decisions_reproduced=False,
        historical_pit_claimed=False,predictive_effectiveness_claimed=False,orders=0,production_registered=False,
        local_identity_fixture=True,direct_local_dispatch=True,keycloak_tested=False,amqp_tested=False,couchdb_tested=False,browser_render_tested=False,
        elapsed_seconds=time.perf_counter()-started,peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin'else 1024))
    (state/'receipt.json').write_text(json.dumps(result,indent=2)+'\n');return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('handoff','provider-root','state'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();print(json.dumps(verify(a.handoff.resolve(),a.provider_root.resolve(),a.state.resolve()),indent=2))
