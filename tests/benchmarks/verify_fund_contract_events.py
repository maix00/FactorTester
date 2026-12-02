"""Local v13 typed-source/catalog/Alpha/Job compatibility; no managed authentication.

The synthetic local fixture identity is inherited from execute_local_fixture.
No network service, production registry, orders or historical availability proof.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict,replace
from datetime import timedelta,timezone
import csv
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
from tests.benchmarks.verify_fund_fee_snapshot import configure,sha


def contract_events(catalog,*,expected_count,expected_hash):
    from traderesearch_data.research.columns import digest
    events=[row for row in catalog['other_relations'] if row.get('relation_kind')=='contract_benchmark_version_event']
    if len(events)!=expected_count or digest(events)!=expected_hash:
        raise ValueError('contract event scope/hash differs')
    for event in events:
        if (event['issuer_main_fund_id'] is not None or event['official_parent_product_verified'] is not False
            or event['historical_PIT_qualified'] is not False or event['contract_excess_computable'] is not False
            or event['published_at'] is not None or event['available_at'] is not None
            or event['old_version']['valid_from'] is not None or event['new_version']['valid_to'] is not None):
            raise ValueError('unknown event identity/time/return qualification was promoted')
    return events


def conditional_groups(rows):
    groups={}
    for row in rows:
        if row['eligible_for_fee_pilot']!='True':continue
        if row['contract_excess_available']!='False' or row['future_predictive_validated']!='False':
            raise ValueError('observed conditional scope became a verified return label')
        groups.setdefault(row['risk_block'],[]).append(row)
    if set(groups)!={'1','2','3'} or any(len(group)!=9 for group in groups.values()):
        raise ValueError('explicit 27-member three-block conditional scope differs')
    if any(sum(row['fee_research_warning']=='True' for row in group)!=2 for group in groups.values()):
        raise ValueError('source warning scope differs')
    return groups


def verify(handoff_path,provider_root,state):
    started=time.perf_counter();handoff_hash=sha(handoff_path);handoff=json.loads(handoff_path.read_bytes())
    if handoff['handoff_version']!=13 or handoff['mode']!='observed_after_capture':raise ValueError('v13 observed source required')
    snapshot=Path(handoff['snapshot_root']);receipt_path=snapshot/'snapshot_receipt.json'
    if sha(receipt_path)!=handoff['source_receipt_sha256']:raise ValueError('source receipt checksum differs')
    receipt=json.loads(receipt_path.read_bytes());before={name:sha(snapshot/name) for name in receipt['files']}
    if before!=receipt['files']:raise ValueError('source bytes differ')
    evidence={**handoff['evidence_checksums'],**{str(provider_root/p):h for p,h in handoff['verification_evidence'].items()}}
    if any(sha(path)!=value for path,value in evidence.items()):raise ValueError('handoff evidence differs')
    old=snapshot.parent/handoff['previous_snapshot'];old_receipt_path=old/'snapshot_receipt.json'
    old_receipt_hash=sha(old_receipt_path)
    old_receipt=json.loads(old_receipt_path.read_bytes());old_before={p:sha(old/p) for p in old_receipt['files']}
    if old_before!=old_receipt['files']:raise ValueError('previous snapshot bytes differ')
    numeric=('nav.jsonl','cash.jsonl','income.jsonl','benchmark.jsonl','fee_quotes.jsonl')
    if any(before[name]!=old_before[name] for name in numeric):raise ValueError('v12 numeric source bytes changed')
    # The source repository may be advancing independently. Export only six
    # declared reader modules from its immutable commit, never its dirty tree.
    export=state.with_name(state.name+'-provider')
    if state.exists() or export.exists():raise ValueError('fresh isolated state and pinned reader required')
    for name in ('src/__init__.py','src/scrape/__init__.py','src/scrape/fund_data/__init__.py',
        'src/scrape/fund_data/bundle/__init__.py','src/scrape/fund_data/bundle/adapter.py','src/scrape/fund_data/bundle/columns.py'):
        target=export/name;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(subprocess.check_output(['git','show',handoff['source_code_commit']+':'+name],cwd=provider_root))
    pin={p.relative_to(export).as_posix():sha(p)for p in export.rglob('*.py')}
    configure(state,export)
    def offline(event,args):
        if event=='socket.connect':raise RuntimeError('local v13 fixture forbids network')
    sys.addaudithook(offline)
    from traderesearch_data.bundles import parse_bundle_manifest,bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.research.columns import ResearchColumn,read_column,aware,digest
    from traderesearch_data.research.catalog import read_catalog
    from sources import registry
    from sources.research import resolve,offers,describe_column
    from src.scrape.fund_data.bundle.adapter import open_snapshot
    bundle=parse_bundle_manifest(json.loads((snapshot/'bundle.json').read_bytes()))
    installation=BundleInstallation('isolated-local-probe','mac-native-probe','fund-v13-probe',bundle.bundle_id,
        bundle.version,bundle_content_fingerprint(bundle),'acceptance-fixture')
    inventory=state/'inventory/fund';inventory.mkdir(parents=True)
    (inventory/'bundle.json').write_bytes((snapshot/'bundle.json').read_bytes())
    (inventory/'research-installation.json').write_text(json.dumps(dict(installation=asdict(installation),
        snapshot_id=receipt['snapshot_id'],content_revision=receipt['content_revision'],snapshot_root=str(snapshot),reader_integration='fund_columns')))
    registry.installed_bundles(refresh=True)
    listing=offers(installation.owner)
    if len(listing)!=1 or len([c for m in listing[0]['members'] for c in m['columns']])!=9:raise ValueError('normal editor metadata coverage differs')
    if 'snapshot_root' in json.dumps(listing) or any(m['id']=='rules' for m in listing[0]['members']):raise ValueError('qualitative event or local path leaked into numeric selector')
    local_asof=(aware(receipt['materialized_at'])+timedelta(seconds=1)).isoformat()
    asof=aware(local_asof).astimezone(timezone.utc).isoformat()
    reader=open_snapshot(snapshot)
    catalog=read_catalog(bundle,installation,reader,snapshot_id=receipt['snapshot_id'],content_revision=receipt['content_revision'],
        identity_members=('share_identity','portfolio_identity'),relation_members=('rules',))
    events=contract_events(catalog,expected_count=handoff['benchmark_event_rows'],expected_hash=handoff['benchmark_event_normalized_sha256'])
    if catalog['historical_availability_claimed']:raise ValueError('catalog browse claimed PIT')
    # Source-owned mode filtering, never derive availability from economic_date.
    for event in events:
        boundary=reader.read('rules',mode='observed_after_capture',product_ref=event['product_ref'],as_of=event['captured_at'])['rows']
        after=reader.read('rules',mode='observed_after_capture',product_ref=event['product_ref'],as_of=(aware(event['captured_at'])+timedelta(microseconds=1)).isoformat())['rows']
        if any(r.get('event_id')==event['event_id'] for r in boundary) or not any(r.get('event_id')==event['event_id'] for r in after):raise ValueError('event capture boundary differs')
    pit_events=[r for r in reader.read('rules',mode='point_in_time',as_of=asof)['rows'] if r.get('relation_kind')=='contract_benchmark_version_event']
    if pit_events:raise ValueError('historical event availability invented')
    columns=[];clock_limitations=[];fee=None;old_reader=open_snapshot(old)
    old_bundle=parse_bundle_manifest(json.loads((old/'bundle.json').read_bytes()))
    old_installation=replace(installation,bundle_version=old_bundle.version,bundle_fingerprint=bundle_content_fingerprint(old_bundle))
    for declaration in handoff['native_column_bindings']:
        member=next(m for m in bundle.members if m.id==declaration['member_id'])
        products=tuple(p.product_ref for p in bundle.product_bindings if p.member_id==member.id)
        selection=ResearchColumn(installation,member.id,declaration['column_key'],receipt['snapshot_id'],receipt['content_revision'],products,'observed_after_capture',asof)
        loaded=read_column(*resolve(selection,owner=installation.owner),selection)
        previous=replace(selection,installation=old_installation,snapshot_id=old_receipt['snapshot_id'],content_revision=old_receipt['content_revision'])
        old_loaded=read_column(old_bundle,old_reader,previous)
        if loaded['selected_rows_sha256']!=old_loaded['selected_rows_sha256']:
            raise ValueError('same-clock previous numeric input differs: '+member.id+':'+selection.column_key)
        if len(loaded['rows'])!=declaration['rows'] or loaded['selected_rows_sha256']!=declaration['selected_rows_sha256']:
            raise ValueError(f"handoff observation scope differs: {member.id}:{selection.column_key}, actual={len(loaded['rows'])}, declared={declaration['rows']}")
        offset_rows=read_column(bundle,reader,replace(selection,as_of=local_asof))
        if offset_rows['selected_rows_sha256']!=loaded['selected_rows_sha256']:
            clock_limitations.append(dict(member=member.id,column=selection.column_key,utc_rows=len(loaded['rows']),
                offset_rows=len(offset_rows['rows']),utc_sha256=loaded['selected_rows_sha256'],offset_sha256=offset_rows['selected_rows_sha256'],
                reason='source adapter applies decision.date without source-timezone normalization for non-fee members'))
        columns.append(dict(member=member.id,column=selection.column_key,rows=len(loaded['rows']),selected_rows_sha256=loaded['selected_rows_sha256'],unit=describe_column(selection,owner=installation.owner)['definition']['unit']))
        if selection.column_key=='management_custody_annual_fraction':fee=selection
    if len(columns)!=9 or fee is None:raise ValueError('nine existing numeric columns required')
    # The 27-member pilot is still tied to v12. Current v13 is checked identical,
    # then compute under the actual frozen v12 installation identity, not rebound.
    old_root=state/'v12-inventory'
    old_inventory=old_root/'fund';old_inventory.mkdir(parents=True)
    (old_inventory/'bundle.json').write_bytes((old/'bundle.json').read_bytes())
    old_installation=replace(old_installation,installation_id='fund-v12-frozen-pilot')
    (old_inventory/'research-installation.json').write_text(json.dumps(dict(installation=asdict(old_installation),
        snapshot_id=old_receipt['snapshot_id'],content_revision=old_receipt['content_revision'],snapshot_root=str(old),reader_integration='fund_columns')))
    os.environ['TR_SOURCE_BUNDLE_ROOT']=str(old_root);registry.BUNDLE_ROOT=old_root
    registry.installed_bundles(refresh=True)
    with (Path(handoff['enhanced_fee_pilot']['results'])/'observations.csv').open(encoding='utf-8-sig',newline='')as stream:rows=list(csv.DictReader(stream))
    groups=conditional_groups(rows)
    from tests.benchmarks.verify_declared_research_job import factor_payload,execute_local_fixture
    from server.jobs.factor_analysis.research_columns import evaluate_columns
    from server.jobs.repository.sqlite import JobRepository
    from alpha.factor import ColumnRef
    jobs=[];frontend=[]
    for block,group in groups.items():
        products=tuple(r['product_ref'] for r in group)
        selection=replace(fee,installation=old_installation,snapshot_id=old_receipt['snapshot_id'],content_revision=old_receipt['content_revision'],products=products,as_of=handoff['enhanced_fee_pilot']['observation_asof'])
        data=read_column(*resolve(selection,owner=installation.owner),selection)
        by_product={r['product_ref']:r for r in data['rows']}
        if set(by_product)!=set(products) or any(by_product[r['product_ref']]['management_custody_annual_fraction']!=float(r['fee_annual_fraction']) for r in group):raise ValueError('conditional fee input differs')
        ranked=evaluate_columns([data],[ColumnRef(selection).cs_ordinal_rank(ascending=False)])[0]
        actual={p:float(ranked[p].iloc[0]) for p in products}
        if {p for p,v in actual.items() if v<=2}!={r['product_ref'] for r in group if r['fee_research_warning']=='True'}:raise ValueError('native within-block warnings differ')
        payload=factor_payload(selection,state);job,reopened=execute_local_fixture(payload,state,job_id='fund-v13-conditional-block-'+block)
        if reopened.result_summary['finite_values']!=9 or reopened.result_summary['orders']!=0:raise ValueError('local Job result differs')
        artifacts=[]
        for artifact in JobRepository().list_artifacts(job_id=job.job_id,owner=installation.owner):
            path=state/'artifacts'/artifact['relative_path']
            if sha(path)!=artifact['content_hash']:raise ValueError('retained artifact differs')
            artifacts.append({'name':artifact['name'],'sha256':sha(path),'bytes':path.stat().st_size})
            if artifact['name']=='factor_series_data':
                saved=json.loads(path.read_bytes());series=saved.get('series',saved.get('factor_series',{}).get('series',[]))
                if {r['product']:r['values'][0] for r in series}!=actual:raise ValueError('persisted ranks differ')
                frontend.append({'result':{'series':series},'job_spec':{'input_kind':'research_columns'}})
        jobs.append(dict(risk_block=block,scope=list(products),job_id=job.job_id,job_spec_hash=job.job_spec_hash,rank_sha256=digest(actual),artifacts=artifacts))
    if len(frontend)!=3:raise ValueError('three retained series required')
    (state/'frontend-input.json').write_text(json.dumps(frontend))
    ui=subprocess.run(['node',str(Path(__file__).with_name('verify_fund_result_model.mjs')),str(state/'frontend-input.json')],check=True,capture_output=True,text=True)
    frontend_result=json.loads(ui.stdout)
    if (sha(handoff_path)!=handoff_hash or sha(receipt_path)!=handoff['source_receipt_sha256']
        or sha(old_receipt_path)!=old_receipt_hash or any(sha(path)!=value for path,value in evidence.items())):raise ValueError('source handoff/evidence changed during read')
    if before!={name:sha(snapshot/name)for name in before} or old_before!={name:sha(old/name)for name in old_before} or pin!={name:sha(export/name)for name in pin}:raise ValueError('readonly source changed')
    result=dict(status='passed_with_source_clock_limitation' if clock_limitations else 'passed',source_clock_limitations=clock_limitations,handoff_sha256=sha(handoff_path),source_code_revision=handoff['source_code_commit'],source_code_sha256=pin,
        snapshot_id=receipt['snapshot_id'],content_revision=receipt['content_revision'],source_receipt_sha256=sha(receipt_path),as_of=asof,
        event_count=len(events),event_sha256=digest(events),event_refs=[e['event_id']for e in events],event_pit_rows=0,event_capture_boundary_excluded=True,
        provider_worktree_read_only=True,pinned_reader_export_bytes=sum((export/name).stat().st_size for name in pin),
        qualitative_events_preserved_in_catalog=True,events_not_numeric=True,editor_numeric_columns=9,columns=columns,
        previous_snapshot=handoff['previous_snapshot'],same_clock_numeric_rows_equal=True,numeric_files_unchanged=True,source_files_unchanged=True,
        pilot_snapshot=handoff['enhanced_fee_pilot']['input_snapshot'],pilot_as_of=handoff['enhanced_fee_pilot']['observation_asof'],conditional_members=27,
        risk_blocks=[9,9,9],within_block_warnings=6,predictive_effectiveness_claimed=False,contract_excess_computable=False,jobs=jobs,
        frontend_model=frontend_result,browser_render_tested=False,direct_local_fixture=True,keycloak_tested=False,amqp_tested=False,couchdb_tested=False,
        orders=0,production_registered=False,elapsed_seconds=time.perf_counter()-started,peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin'else 1024))
    (state/'receipt.json').write_text(json.dumps(result,indent=2)+'\n');return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('handoff','provider-root','state'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();print(json.dumps(verify(args.handoff.resolve(),args.provider_root.resolve(),args.state.resolve()),indent=2))
