"""Bounded source-owner handoff: reproduce one real cash row without correcting it."""
from datetime import timedelta
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
from tests.benchmarks.fund_snapshot_fixture import cash_clock_difference
from tests.benchmarks.verify_fund_fee_snapshot import sha


def verify(handoff_path,provider_root,state):
    from traderesearch_data.research.columns import aware
    if state.exists():raise ValueError('fresh source-clock evidence directory required')
    h=json.loads(handoff_path.read_bytes());snapshot=Path(h['snapshot_root'])
    if sha(snapshot/'snapshot_receipt.json')!=h['source_receipt_sha256']:raise ValueError('source receipt differs')
    original=json.loads((snapshot/'snapshot_receipt.json').read_bytes())
    before={name:sha(snapshot/name) for name in original['files']}
    if before!=original['files']:raise ValueError('source snapshot differs')
    state.mkdir(parents=True)
    code=subprocess.check_output(['git','show',h['source_code_commit']+':src/scrape/fund_data/bundle/adapter.py'],cwd=provider_root)
    adapter=state/'source_adapter.py';adapter.write_bytes(code)
    spec=importlib.util.spec_from_file_location('tr443_cash_clock_pinned_source',adapter)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    asof=(aware(original['materialized_at'])+timedelta(seconds=1)).isoformat()
    full=cash_clock_difference(module.open_snapshot(snapshot),asof)
    if full['same_rows'] or len(full['different_rows'])!=1:raise ValueError('expected single real cash offset defect not reproduced')
    minimal=state/'one-row';minimal.mkdir()
    data=(json.dumps(full['different_rows'][0],ensure_ascii=False)+'\n').encode()
    (minimal/'cash.jsonl').write_bytes(data)
    receipt={'snapshot_id':original['snapshot_id'],'content_revision':original['content_revision'],
        'materialized_at':original['materialized_at'],'files':{'cash.jsonl':hashlib.sha256(data).hexdigest()}}
    (minimal/'snapshot_receipt.json').write_text(json.dumps(receipt))
    reproduced=cash_clock_difference(module.open_snapshot(minimal),asof)
    assert reproduced['same_instant'] and reproduced['utc_rows']==0 and reproduced['offset_rows']==1
    row=full['different_rows'][0]
    if not aware(row['captured_at'])<aware(full['utc_asof']):raise ValueError('repro row was not actually captured before decision')
    if before!={name:sha(snapshot/name)for name in before}:raise ValueError('original source changed')
    report={'status':'reproduced_source_offset_defect','source_commit':h['source_code_commit'],
        'source_adapter_sha256':sha(adapter),'source_receipt_sha256':h['source_receipt_sha256'],
        'full_snapshot_counts':{k:v for k,v in full.items()if k!='different_rows'},'minimal_input':reproduced,
        'one_row_sha256':sha(minimal/'cash.jsonl'),'original_snapshot_unchanged':True,
        'expected_invariant':'One decision instant selects identical observed rows regardless of timestamp offset. Compare captured_at as an aware instant; economic_date remains a source civil date under an explicit source calendar, never visitor/UTC date.',
        'expected_for_this_row':'Under the already used +08 source calendar, both decisions include this row (1/1), since capture is strictly before decision and economic date is the source calendar day. Source owner must declare this civil-date calendar explicitly.',
        'historical_pit_expected':0,'source_fix_applied':False,'owner':'fund_scraper',
        'recommended_regressions':['same instant UTC/+08','strict equality at captured_at excluded','UTC/Paris/New York DST offsets preserve membership','economic dates not reinterpreted as UTC timestamps'],
        'fix_boundary':'New source-owned adapter revision; never modify old snapshot bytes, fill publication clocks, or change platform auth.'}
    (state/'receipt.json').write_text(json.dumps(report,indent=2)+'\n');return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('handoff','provider-root','state'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();print(json.dumps(verify(a.handoff.resolve(),a.provider_root.resolve(),a.state.resolve()),indent=2))
