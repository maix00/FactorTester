"""Portable guards for qualitative event and conditional observation consumption."""
from copy import deepcopy
from pathlib import Path
import json
import subprocess
import pytest
from tests.benchmarks.verify_fund_contract_events import contract_events,conditional_groups
from traderesearch_data.research.catalog import product_catalog
from traderesearch_data.research.columns import digest


def test_catalog_keeps_qualitative_event_unknown_parent_and_unproved_clocks():
    event={'event_id':'notice','relation_kind':'contract_benchmark_version_event','product_ref':'share:A',
        'issuer_main_fund_id':None,'official_parent_product_verified':False,'historical_PIT_qualified':False,
        'contract_excess_computable':False,'published_at':None,'available_at':None,
        'old_version':{'valid_from':None,'valid_to':'2026-11-30'},'new_version':{'valid_from':'2026-11-30','valid_to':None}}
    catalog=product_catalog([{'product_ref':'share:A','source_ref':'source-proof'}],[event])
    assert catalog['parent_relations']==[] and catalog['classifications']==[]
    assert contract_events(catalog,expected_count=1,expected_hash=digest([event]))==[event]
    forged=deepcopy(catalog);forged['other_relations'][0]['published_at']='2026-11-30T00:00:00+08:00'
    with pytest.raises(ValueError,match='promoted'):
        contract_events(forged,expected_count=1,expected_hash=digest(forged['other_relations']))


def conditional_rows():
    return [{'risk_block':str(block),'eligible_for_fee_pilot':'True','contract_excess_available':'False',
             'future_predictive_validated':'False','fee_research_warning':str(index<2)}
        for block in range(1,4) for index in range(9)]


def test_conditional_groups_do_not_merge_or_promote_observation_labels():
    rows=conditional_rows();assert [len(g)for g in conditional_groups(rows).values()]==[9,9,9]
    with pytest.raises(ValueError,match='27-member'):conditional_groups(rows[:-1])
    rows[0]['future_predictive_validated']='True'
    with pytest.raises(ValueError,match='verified return'):conditional_groups(rows)


def test_existing_frontend_factor_model_consumes_three_separate_nonbar_results(tmp_path):
    rows=[{'result':{'series':[{'product':'share:'+str(i),'dates':['2026-12-02'],'values':[i+1]}for i in range(9)]},
        'job_spec':{'input_kind':'research_columns'}}for _ in range(3)]
    fixture=tmp_path/'results.json';fixture.write_text(json.dumps(rows))
    script=Path(__file__).with_name('verify_fund_result_model.mjs')
    result=subprocess.run(['node',str(script),str(fixture)],check=True,capture_output=True,text=True)
    assert json.loads(result.stdout)['series']==27
