"""FOF's broad peer label must not replace an explicit four-share scope."""
import datetime
import json
from pathlib import Path
import subprocess
import pytest
from tests.benchmarks.verify_fund_fip_groups import group_scope


def test_two_four_member_groups_cannot_be_merged_by_shared_economic_label():
    summary={'denominator':4,'complete_members':4,'contract_excess_available':False,
        'same_risk_or_historical_eligibility_certified':False,'as_of':'2026-11-30','window_start':'2026-08-25'}
    rows=[{'product_ref':f'share:{i}','economic_peer_group':'same-broad-label',
        'snapshot_id':'v15','as_of':summary['as_of'],'window_start':summary['window_start']}for i in range(8)]
    first=group_scope(rows[:4],summary,size=4);second=group_scope(rows[4:],summary,size=4)
    assert len(first)==len(second)==4 and set(first).isdisjoint(second)
    with pytest.raises(ValueError,match='complete'):group_scope(rows,summary,size=4)
    summary['same_risk_or_historical_eligibility_certified']=None
    with pytest.raises(ValueError,match='promoted'):group_scope(rows[:4],summary,size=4)


def test_existing_frontend_model_keeps_two_four_share_64_date_results(tmp_path):
    dates=[(datetime.date(2026,8,25)+datetime.timedelta(days=i)).isoformat()for i in range(64)]
    groups=[{'result':{'series':[{'product':f'group{g}:share{i}','dates':dates,'values':[float(i+1)]*64}for i in range(4)]},
        'job_spec':{'input_kind':'research_columns'}}for g in range(2)]
    path=tmp_path/'results.json';path.write_text(json.dumps(groups))
    result=subprocess.run(['node',str(Path(__file__).with_name('verify_fund_result_model.mjs')),str(path),
        json.dumps({'groups':2,'series':4,'points':64})],check=True,capture_output=True,text=True)
    value=json.loads(result.stdout);assert value['series']==8 and value['civil_dates'] and not value['rendered_browser']
