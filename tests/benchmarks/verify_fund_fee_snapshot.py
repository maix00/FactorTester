"""Consume an immutable source-owned fee handoff through existing research paths.

Local direct-dispatch fixture only. No HTTP, AMQP, Keycloak, CouchDB, production
registration, historical fee backfill, prediction label or order is certified.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict, replace
from datetime import datetime,timezone
import csv
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import resource
import sys
import time


def sha(path):
    with Path(path).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def load_cohort(path,expected):
    with Path(path).open(encoding='utf-8-sig',newline='') as stream:rows=list(csv.DictReader(stream))
    refs=tuple(row.get('product_ref') or 'cn_public_fund_share:'+row['code'] for row in rows)
    if len(refs)!=expected or len(set(refs))!=expected:raise ValueError('explicit cohort coverage differs')
    return refs,rows


def provider_pin(root,revision):
    files=('src/__init__.py','src/scrape/__init__.py','src/scrape/fund_data/__init__.py',
        'src/scrape/fund_data/bundle/__init__.py','src/scrape/fund_data/bundle/adapter.py',
        'src/scrape/fund_data/bundle/columns.py')
    hashes={}
    for relative in files:
        pinned=subprocess.check_output(['git','show',revision+':'+relative],cwd=root)
        current=(root/relative).read_bytes()
        if current!=pinned:raise ValueError('source reader differs from declared handoff code revision')
        hashes[relative]=hashlib.sha256(current).hexdigest()
    return hashes


def configure(state,provider_root):
    if state.exists():raise ValueError('fresh isolated state required')
    state.mkdir(parents=True)
    sys.path.append(str(provider_root))
    os.environ.update(TR_SOURCE_BUNDLE_ROOT=str(state/'inventory'),TR_MANAGER_ENDPOINT='',
        GTHT_JOB_ARTIFACT_ROOT=str(state/'artifacts'),FACTORTESTER_JOB_DB=str(state/'jobs.sqlite'),
        TRADERESEARCH_CONTROL_DATABASE_URL='',FACTORTESTER_CONTROL_DATABASE_URL='',
        TRADERESEARCH_COUCHDB_AUTHORITY='0',FACTORTESTER_COUCHDB_URL='',TRADERESEARCH_COUCHDB_URL='',
        MPLCONFIGDIR=str(state/'mpl'),OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',RAYON_NUM_THREADS='1')
    import settings
    from scripts import data_dir
    settings.CACHE_DB_PATH=state/'jobs.sqlite';settings.CACHE_DIR=state/'cache'
    data_dir.CACHE_DB_PATH=settings.CACHE_DB_PATH
    from tools.data.sqlite.factor_source_store import _ensure_schema
    with sqlite3.connect(settings.CACHE_DB_PATH) as connection:_ensure_schema(connection)


def verify(handoff_path,provider_root,state):
    started=time.perf_counter()
    handoff=json.loads(handoff_path.read_bytes())
    if handoff['handoff_version']!=12 or handoff['mode']!='observed_after_capture':
        raise ValueError('this acceptance targets the v12 observed fee handoff')
    snapshot=Path(handoff['snapshot_root']);receipt_path=snapshot/'snapshot_receipt.json'
    if sha(receipt_path)!=handoff['source_receipt_sha256']:raise ValueError('source receipt checksum differs')
    receipt=json.loads(receipt_path.read_bytes())
    before={name:sha(snapshot/name) for name in receipt['files']}
    if before!=receipt['files']:raise ValueError('immutable source files differ')
    for name,digest in handoff['evidence_checksums'].items():
        if sha(name)!=digest:raise ValueError('declared handoff evidence checksum differs')
    code_pin=provider_pin(provider_root,handoff['source_code_commit'])
    configure(state,provider_root)
    # This fixture must not contact a service even if inherited machine settings exist.
    def offline(event,args):
        if event=='socket.connect':raise RuntimeError('local fee fixture forbids network service access')
    sys.addaudithook(offline)
    from traderesearch_data.bundles import parse_bundle_manifest,bundle_content_fingerprint
    from traderesearch_data.execution import BundleInstallation
    from traderesearch_data.research.columns import ResearchColumn,read_column,aware,digest
    from sources import registry
    from sources.research import resolve,describe_column
    bundle=parse_bundle_manifest(json.loads((snapshot/'bundle.json').read_bytes()))
    installation=BundleInstallation('isolated-local-probe','mac-native-probe','fund-v12-fee-probe',
        bundle.bundle_id,bundle.version,bundle_content_fingerprint(bundle),'acceptance-fixture')
    inventory=state/'inventory/fund';inventory.mkdir(parents=True)
    (inventory/'bundle.json').write_bytes((snapshot/'bundle.json').read_bytes())
    (inventory/'research-installation.json').write_text(json.dumps(dict(installation=asdict(installation),
        snapshot_id=receipt['snapshot_id'],content_revision=receipt['content_revision'],snapshot_root=str(snapshot),reader_integration='fund_columns')))
    registry.installed_bundles(refresh=True)
    asof=handoff['observation_asof']
    columns=[];fee=None
    for member in bundle.members:
        products=tuple(p.product_ref for p in bundle.product_bindings if p.member_id==member.id)
        for column in member.data_columns:
            selection=ResearchColumn(installation,member.id,column.key,receipt['snapshot_id'],receipt['content_revision'],products,'observed_after_capture',asof)
            loaded=read_column(*resolve(selection,owner=installation.owner),selection)
            semantics=describe_column(selection,owner=installation.owner)
            if semantics['definition']['unit']!=json.loads((snapshot/'field_semantics.json').read_bytes())['members'][member.id][column.key]['unit']:
                raise ValueError('live provider and frozen unit semantics differ')
            item=dict(member=member.id,column=column.key,rows=len(loaded['rows']),column_ref=selection.ref,
                selected_rows_sha256=loaded['selected_rows_sha256'],unit=semantics['definition']['unit'],
                null_rows=sum(row[loaded['source_column']] is None for row in loaded['rows']))
            columns.append(item)
            if member.id=='fee_quote':
                utc=replace(selection,as_of=aware(asof).astimezone(timezone.utc).isoformat())
                utc_rows=read_column(*resolve(utc,owner=installation.owner),utc)
                if utc_rows['selected_rows_sha256']!=loaded['selected_rows_sha256']:raise ValueError('same-instant offset changed observed rows')
                pit=replace(selection,mode='point_in_time')
                if read_column(*resolve(pit,owner=installation.owner),pit)['rows']:raise ValueError('historical fee availability unexpectedly claimed')
                if column.key=='management_custody_annual_fraction':fee=(selection,loaded)
    if len(columns)!=handoff['declared_numeric_columns'] or len(bundle.members)!=handoff['members']:raise ValueError('typed schema coverage differs')
    if fee is None:raise ValueError('declared combined fee input missing')
    selection,loaded=fee
    if len(loaded['rows'])!=341 or sum(row['management_custody_annual_fraction'] is None for row in loaded['rows'])!=1:
        raise ValueError('expected observed null coverage differs')
    first=min(loaded['rows'],key=lambda row:aware(row['captured_at']))
    boundary=replace(selection,as_of=first['captured_at'])
    if read_column(*resolve(boundary,owner=installation.owner),boundary)['rows']:raise ValueError('capture boundary leaked current/future rows')
    # Installation revision is frozen; changing only the requested snapshot must fail.
    try:resolve(replace(selection,content_revision='different-revision'),owner=installation.owner)
    except ValueError:revision_rejected=True
    else:raise ValueError('different frozen source revision unexpectedly resolved')
    etf_path=Path(handoff['ETF_current_factor']['study_path'])/'factors.csv'
    etf,expected=load_cohort(etf_path,25)
    enhanced,enhanced_rows=load_cohort(Path(handoff['enhanced300_input_reuse']['inputs']),66)
    cohorts={}
    for label,products,reference in (('etf25',etf,expected),('enhanced66',enhanced,enhanced_rows)):
        selected=replace(selection,products=products)
        rows=read_column(*resolve(selected,owner=installation.owner),selected)
        by_ref={row['product_ref']:row for row in rows['rows']}
        if set(by_ref)!=set(products):raise ValueError('fee cohort input missing')
        for ref,source in zip(products,reference,strict=True):
            if by_ref[ref]['management_custody_annual_fraction']!=float(source['fee_quote_annual_fraction']):raise ValueError('fee input differs from checksum-bound source release')
        if len({row['economic_date'] for row in rows['rows']})!=1:raise ValueError('explicit common capture-date cohort required for this fixture')
        cohorts[label]={'rows':len(rows['rows']),'selected_rows_sha256':rows['selected_rows_sha256'],'column_ref':selected.ref}
    # Ordinary Alpha expression + existing frozen-factor planner/Job runner.
    from tests.benchmarks.verify_declared_research_job import factor_payload,execute_local_fixture
    from server.jobs.factor_analysis.research_columns import evaluate_columns
    from alpha.factor import ColumnRef
    selected=replace(selection,products=etf)
    data=read_column(*resolve(selected,owner=installation.owner),selected)
    ranks=evaluate_columns([data],[ColumnRef(selected).cs_ordinal_rank(ascending=False)])[0]
    expected_ranks={row['product_ref']:float(row['fee_rank']) for row in expected}
    actual={product:float(ranks[product].iloc[0]) for product in etf}
    if actual!=expected_ranks:raise ValueError('Alpha native fee ranks differ from frozen independent source output')
    payload=factor_payload(selected,state)
    job,reopened=execute_local_fixture(payload,state,job_id='fund-v12-etf-fee-observed')
    if reopened.result_summary['finite_values']!=25 or reopened.result_summary['orders']!=0:raise ValueError('normal local Job result differs')
    from server.jobs.repository.sqlite import JobRepository
    records=JobRepository().list_artifacts(job_id=job.job_id,owner=installation.owner)
    artifacts=[];data_seen=False
    for row in records:
        path=state/'artifacts'/row['relative_path']
        if sha(path)!=row['content_hash']:raise ValueError('fresh retained artifact hash differs')
        artifacts.append({'name':row['name'],'sha256':row['content_hash'],'bytes':path.stat().st_size})
        if row['name']=='factor_series_data':
            saved=json.loads(path.read_bytes())
            # Match the native direct result against the ordinary persisted series.
            series=saved.get('series',saved.get('factor_series',{}).get('series',[]))
            output={item['product']:item['values'][0] for item in series}
            if output!=actual:raise ValueError('persisted Job series differs from native direct path')
            data_seen=True
    if not data_seen:raise ValueError('selected factor series artifact missing')
    if code_pin!={name:sha(provider_root/name) for name in code_pin}:raise ValueError('source reader changed during acceptance')
    if before!={name:sha(snapshot/name) for name in receipt['files']} or sha(receipt_path)!=handoff['source_receipt_sha256']:
        raise ValueError('source changed during readonly acceptance')
    result=dict(status='passed',snapshot_id=receipt['snapshot_id'],content_revision=receipt['content_revision'],
        provider_code_revision=handoff['source_code_commit'],provider_code_sha256=code_pin,
        handoff_factor_input_rows_marker=handoff['factor_input_rows'],full_nav_rows=next(c['rows'] for c in columns if c['member']=='nav'),
        handoff_sha256=sha(handoff_path),source_receipt_sha256=sha(receipt_path),as_of=asof,
        columns=columns,cohorts=cohorts,native_etf_rank_sha256=digest(actual),job_id=job.job_id,job_spec_hash=job.job_spec_hash,
        artifacts=artifacts,revision_mismatch_rejected=revision_rejected,capture_boundary_excluded=True,
        same_instant_offsets_equal=True,historical_fee_pit_rows=0,source_files_unchanged=True,
        fee_unit='annual_fraction',fee_subtracted_from_nav=False,predictive_effectiveness_claimed=False,
        elapsed_seconds=time.perf_counter()-started,peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*(1 if sys.platform=='darwin' else 1024),orders=0,production_registered=False,
        direct_local_dispatch=True,amqp_tested=False,keycloak_tested=False,couchdb_tested=False)
    (state/'receipt.json').write_text(json.dumps(result,indent=2)+'\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--handoff',type=Path,required=True);parser.add_argument('--provider-root',type=Path,required=True)
    parser.add_argument('--state',type=Path,required=True);args=parser.parse_args()
    print(json.dumps(verify(args.handoff.resolve(),args.provider_root.resolve(),args.state.resolve()),indent=2))
