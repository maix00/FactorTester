"""Portable local-fixture coverage; actual licensed-source receipt is separate."""
import sqlite3
import pytest
from tests.benchmarks.verify_fund_fee_snapshot import load_cohort


def test_explicit_fee_cohort_keeps_share_identity_and_utf8_bom(tmp_path):
    path=tmp_path/'inputs.csv';path.write_text('code,fee_quote_annual_fraction\n000001,0.002\n000002,0.003\n',encoding='utf-8-sig')
    refs,rows=load_cohort(path,2)
    assert refs==('cn_public_fund_share:000001','cn_public_fund_share:000002')
    assert rows[0]['fee_quote_annual_fraction']=='0.002'
    with pytest.raises(ValueError,match='coverage'):load_cohort(path,3)


def test_shared_existing_local_job_fixture_uses_explicit_payload_owner(tmp_path,monkeypatch):
    import settings
    from sources import registry
    from tests.benchmarks.managed_job_source import install
    from tests.benchmarks.verify_declared_research_job import factor_payload,execute_local_fixture
    from tools.data.sqlite.factor_source_store import _ensure_schema
    monkeypatch.setattr(settings,'CACHE_DB_PATH',tmp_path/'jobs.sqlite')
    monkeypatch.setattr(settings,'CACHE_DIR',tmp_path/'cache')
    monkeypatch.setattr(registry,'BUNDLE_ROOT',tmp_path/'inventory')
    monkeypatch.setattr(registry,'_INVENTORY',None);monkeypatch.setattr(registry,'_MODULES',())
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv('GTHT_JOB_ARTIFACT_ROOT',str(tmp_path/'artifacts'))
    monkeypatch.setenv('TRADERESEARCH_COUCHDB_AUTHORITY','0')
    monkeypatch.setenv('TRADERESEARCH_CONTROL_DATABASE_URL','')
    monkeypatch.setenv('FACTORTESTER_CONTROL_DATABASE_URL','')
    with sqlite3.connect(settings.CACHE_DB_PATH) as connection:_ensure_schema(connection)
    selection=install(tmp_path,'explicit-fixture-owner')
    payload=factor_payload(selection,tmp_path)
    job,result=execute_local_fixture(payload,tmp_path,job_id='shared-research-fixture')
    assert job.owner=='explicit-fixture-owner' and result.result_summary['finite_values']==5
    assert result.result_summary['orders']==0
