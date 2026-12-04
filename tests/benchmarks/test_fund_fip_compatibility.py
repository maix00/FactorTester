"""Scope/version guards and exact-offset comparison helpers, no remote service."""
from datetime import datetime
from pathlib import Path
import json
import subprocess
import pytest
from tests.benchmarks.verify_fund_fip_groups import group_scope
from tests.benchmarks.fund_snapshot_fixture import cash_clock_difference


def group_rows():
    return [{'product_ref':f'share:{i}','snapshot_id':'frozen-v14','as_of':'2026-12-02','window_start':'2026-08-27'}for i in range(5)]


def test_each_five_member_group_keeps_its_complete_window_and_snapshot():
    summary={'denominator':5,'complete_members':5,'index_excess_available':False,
        'same_contract_or_risk_certified':False,'as_of':'2026-12-02','window_start':'2026-08-27'}
    rows=group_rows();assert len(group_scope(rows,summary))==5
    rows[0]['snapshot_id']='other-version'
    with pytest.raises(ValueError,match='mixed'):group_scope(rows,summary)
    with pytest.raises(ValueError,match='complete'):group_scope(rows[:-1],summary)


def test_cash_probe_records_unchanged_civil_label_and_same_instant_counterexample():
    row={'product_ref':'share:A','economic_date':'2026-12-03','captured_at':'2026-12-03T00:00:00+08:00','cash_per_share':0.1}
    class SourceReader:
        def read(self,member,*,as_of,mode):
            assert member=='cash' and mode=='observed_after_capture'
            return {'rows':[row] if datetime.fromisoformat(as_of).date().isoformat()>='2026-12-03' else []}
    result=cash_clock_difference(SourceReader(),'2026-12-03T01:17:29.267667+08:00')
    assert result['same_instant'] and not result['same_rows']
    assert result['utc_rows']==0 and result['offset_rows']==1 and result['different_rows']==[row]
    assert row['economic_date']=='2026-12-03' and not result['historical_publication_inferred']


def test_frontend_existing_model_accepts_two_independent_64_day_five_share_groups(tmp_path):
    import datetime
    days=[(datetime.date(2026,8,27)+datetime.timedelta(days=i)).isoformat()for i in range(64)]
    groups=[{'result':{'series':[{'product':f'group{g}:share{i}','dates':days,'values':[float(i+1)]*64}for i in range(5)]},
        'job_spec':{'input_kind':'research_columns'}}for g in range(2)]
    file=tmp_path/'groups.json';file.write_text(json.dumps(groups))
    result=subprocess.run(['node',str(Path(__file__).with_name('verify_fund_result_model.mjs')),str(file),
        json.dumps({'groups':2,'series':5,'points':64})],check=True,capture_output=True,text=True)
    value=json.loads(result.stdout);assert value['blocks']==2 and value['series']==10 and value['civil_dates']
