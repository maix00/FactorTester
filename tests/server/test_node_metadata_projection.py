"""Partial read projections preserve authority and normal node ownership checks."""
import pytest
from server.jobs.models import JobRecord
from server.jobs.repository.sqlite import JobRepository
from server.jobs.repository import queries
from server.jobs.states import JobStatus


def seeded(tmp_path):
    repo = JobRepository(tmp_path/'jobs.sqlite')
    record = repo.create(JobRecord(job_id='metadata-unit',run_id='r',workspace_id='w',owner='alice',
        owner_issuer='urn:unit',owner_subject='alice-unit',kind='screening',status=JobStatus.SUBMITTED,
        deployment_id='route',service_port=8000,run_spec_hash='a'*64,
        job_spec={'run_spec':{'screening_input':{'bulk_probe':'x'*1000000},'other':'keep'},
                  'execution_binding':{'target':{'node_id':'node','manager_id':'manager'},'route_id':'route','service_port':8000}}))
    return repo,record


def reject_bulk(monkeypatch):
    original=queries._loads
    def read(value,*args):
        assert not value or '"bulk_probe":' not in value, 'bulk input reached Python JSON decoder'
        return original(value,*args)
    monkeypatch.setattr(queries,'_loads',read)


def test_list_omits_source_before_python_decoder(tmp_path,monkeypatch):
    repo,original=seeded(tmp_path)
    reject_bulk(monkeypatch)
    listed=repo.list_with_metadata(owner='alice')[0]['job']
    assert listed.summary()==original.summary()
    assert listed.job_spec['run_spec']['other']=='keep'
    assert listed.job_spec['run_spec']['input_projection']=='reference'
    assert repo.list_with_metadata(owner='other')==[]
    monkeypatch.undo()
    assert repo.require(original.job_id).job_spec==original.job_spec


def test_node_metadata_cannot_be_used_as_frozen_authority(tmp_path,monkeypatch):
    repo,original=seeded(tmp_path)
    reject_bulk(monkeypatch)
    record=repo.require_node_metadata(original.job_id)
    assert record.owner==original.owner and record.owner_subject==original.owner_subject
    assert record.attempt==original.attempt and record.status==original.status
    assert record.job_spec['execution_binding']==original.job_spec['execution_binding']
    assert record.job_spec['input_projection']=='node-metadata'
    assert 'run_spec' not in record.job_spec
    assert record.job_spec_hash==original.job_spec_hash
    from server.jobs.dispatch.node_service import ExecutionNodeService,record_to_wire
    service=ExecutionNodeService(repo,manager_id='manager')
    # All authorization inputs still come from the same authoritative row.
    with pytest.raises(PermissionError):
        service._record('other',{'job_id':record.job_id,'attempt':1},metadata=True)
    with pytest.raises(PermissionError):
        service._record('node',{'job_id':record.job_id,'attempt':2},metadata=True)
    assert service._record('node',{'job_id':record.job_id,'attempt':1},metadata=True).owner=='alice'
    with pytest.raises(ValueError, match="not frozen Job authority"):
        record_to_wire(record,repo) # no fabricated full RunSpec
    with pytest.raises(KeyError):repo.require_node_metadata('absent')
    monkeypatch.undo()
    assert repo.require(original.job_id).job_spec==original.job_spec


def test_legacy_malformed_json_still_lists_and_cannot_authorize_node(tmp_path):
    repo, original = seeded(tmp_path)
    with repo._connection() as conn:
        conn.execute('update research_jobs set job_spec_json=? where job_id=?', ('{', original.job_id))
    assert repo.list_with_metadata(owner='alice')[0]['job'].job_spec == {}
    from server.jobs.dispatch.node_service import ExecutionNodeService
    with pytest.raises(PermissionError):
        ExecutionNodeService(repo, manager_id='manager')._record(
            'node', {'job_id': original.job_id, 'attempt': 1}, metadata=True)


def test_non_screening_list_keeps_existing_inline_contract(tmp_path):
    repo, original = seeded(tmp_path)
    with repo._connection() as conn:
        conn.execute("update research_jobs set kind='ic' where job_id=?", (original.job_id,))
    assert repo.list_with_metadata(owner='alice')[0]['job'].job_spec == original.job_spec
