"""Export only existing public T/TL facts, preserving provenance; no DB copying."""
from __future__ import annotations
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

LIFECYCLE_COLUMNS = ('exchange','product_code','contract_code','list_date','last_trading_date','source_query_date','source_function','fetched_at')
RULE_COLUMNS = ('provider','source_key','instrument','instrument_type','scope_type','field_name','effective_trading_day','effective_timestamp','value','value_type','contract_codes','contract_scope_type','source_url','source_date','source_notice_id')


def export(source: Path, target: Path) -> dict:
    with closing(sqlite3.connect(Path(source).resolve().as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        lifecycle = [dict(r) for r in db.execute('SELECT '+','.join(LIFECYCLE_COLUMNS)+" FROM src_contract_lifecycle WHERE exchange='CFFEX' AND contract_code IN ('T2403','TL2403') ORDER BY contract_code")]
        rules = [dict(r) for r in db.execute('SELECT '+','.join(RULE_COLUMNS)+" FROM historical_field_values WHERE provider='Agent:CFFEX' AND instrument IN ('T','TL') AND effective_trading_day<='2024-01-02' ORDER BY instrument,field_name,effective_trading_day,source_key LIMIT 101")]
    if len(lifecycle) != 2 or len(rules) > 100 or not rules:
        raise ValueError('exact bounded T2403/TL2403 lifecycle and existing public rules required')
    if any(not r['source_function'] or not r['source_query_date'] for r in lifecycle):
        raise ValueError('lifecycle provenance missing')
    if any(not r['source_url'] or not r['source_notice_id'] or not r['source_date'] for r in rules):
        raise ValueError('historical rule provenance missing')
    value = {'schema_version':1,'scope':{'contracts':['T2403','TL2403'],'window':'2024-01-02T01:31:00Z/2024-01-02T02:00:00Z'},
             'lifecycle':lifecycle,'historical_rules':rules,'contains_market_data':False,'contains_private_records':False,
             'provenance_limit':'Existing recorded public source URLs/effective dates; not independently reverified here. Retrospective current contract-table assertions do not certify complete historical rules.',
             'full_trading_qualified':False,'known_gap':'LeoMax term table has no SETTLEMENT_PRICE; complete historical trading-rule coverage not established.'}
    data = (json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()
    if len(data) > 64*1024:
        raise ValueError('metadata supplement exceeds 64 KiB')
    with Path(target).open('xb') as out: out.write(data)
    return {'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'lifecycle_rows':len(lifecycle),'rule_rows':len(rules),'full_trading_qualified':False}
