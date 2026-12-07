"""Focused positive offline projection -> existing Job sink contract."""
import json
from tests.benchmarks import verify_v16_closeout as fixture


def test_source_owned_projection_uses_existing_sink_and_omits_host_path(tmp_path,monkeypatch):
    output=tmp_path/'output';output.mkdir()
    snapshot={'contract':'fund-offline-closeout.v1','candidate_version':'frozen','source_snapshot':'source',
        'analysis_business_date':'2026-12-03','clock_simulation':False,'current_peer_rows':2,
        'current_status_counts':{'watch':2},'full_snapshot_csv':'/private/source-only/path'}
    (output/'snapshot.json').write_text(json.dumps(snapshot));(output/'receipt.json').write_text('{}')
    for name in ('current_peer_candidates','eight_class_summary'):(output/(name+'.csv')).write_text('code,status\nA,watch\n')
    monkeypatch.setattr(fixture,'source_command',lambda spec,out:{'reused':True})
    class Cancel:
        def is_set(self):return False
    class Sink:
        def __init__(self):self.artifacts={}
        def emit_core_artifact(self,name,value):self.artifacts[name]=value
        def emit_bytes_artifact(self,name,value,**kwargs):self.artifacts[name]=value
        def emit_result_summary(self,value):self.result=value
    sink=Sink();fixture.run_projection({'projection':{'owned_output':str(output)}},sink,Cancel())
    assert 'full_snapshot_csv'not in sink.artifacts['result']
    assert sink.artifacts['result']['current_status_counts']=={'watch':2}
    assert set(sink.artifacts)=={'result','source_receipt','current_peer_candidates','eight_class_summary'}
    assert sink.result['source_result_reused'] and sink.result['orders']==0
    assert not sink.result['formal_predictive_acceptance']
