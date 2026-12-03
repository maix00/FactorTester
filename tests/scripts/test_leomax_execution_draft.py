"""Offline actual descriptor/envelope/receipt contracts; no plugin or service I/O."""
import ast
import json
from pathlib import Path
import subprocess
import pytest
from traderesearch_data.execution import deployment_from_dict
from server.jobs.dispatch.contract import DispatchMessage
from server.jobs.dispatch.remote import load_node_descriptor,validate_node_runtime_revision

ROOT=Path(__file__).resolve().parents[2]
DRAFT=ROOT/'docs/deployment-drafts/leomax-public/plan.json'


def test_reviewed_target_parses_but_draft_cannot_pose_as_installed_image(tmp_path):
    value=json.loads(DRAFT.read_bytes());target=deployment_from_dict(value['proposed_descriptor']['target'])
    assert target.manager_id=='remote-main' and target.node_id=='leomax-exec-01'
    loaded=load_node_descriptor(DRAFT,manager_id='remote-main')
    assert 'target'not in loaded  # wrapper is review material, not a runtime node.json
    (tmp_path/'.deployment-revision').write_text(value['known_candidate_runtime']['image_revision'])
    with pytest.raises(ValueError,match='differs from actual image'):
        validate_node_runtime_revision(value['proposed_descriptor'],root=tmp_path)


def test_recorded_public_manager_dispatch_envelope_has_current_wire_shape():
    revision=json.loads(DRAFT.read_bytes())['owning_manager']['last_observed_revision']
    source=subprocess.check_output(['git','show',revision+':server/jobs/dispatch/contract.py'],cwd=ROOT,text=True)
    tree=ast.parse(source)
    version=next(node.value.value for node in tree.body if isinstance(node,ast.Assign)and any(isinstance(t,ast.Name)and t.id=='SCHEMA_VERSION'for t in node.targets))
    old=next(node for node in tree.body if isinstance(node,ast.ClassDef)and node.name=='DispatchMessage')
    fields={node.target.id for node in old.body if isinstance(node,ast.AnnAssign)}
    message=DispatchMessage('offline-node-draft',1,'review-only','a'*64,'b'*64,8000).to_dict()
    assert version==message['schema_version'] and fields==set(message)
    assert DispatchMessage.from_dict(message).to_dict()==message
    # This checks only the JSON envelope, not RPC actions, factor IR or a live grant.


def test_worker_and_publisher_derive_same_node_scoped_queue_without_connecting(monkeypatch):
    from types import SimpleNamespace
    from server.jobs.dispatch import remote
    from server.jobs.dispatch.celery_app import create_app
    from server.jobs.dispatch.node_service import target_route
    from server.jobs.dispatch.dispatcher import KombuPublisher
    descriptor=json.loads(DRAFT.read_bytes())['proposed_descriptor']
    monkeypatch.setenv('TR_MANAGER_ENDPOINT','https://fixture.invalid')
    monkeypatch.setattr(remote,'remote_repository_from_env',lambda:SimpleNamespace(descriptor=descriptor))
    app=create_app(broker_url='memory://',queue='review-only')
    message=DispatchMessage('offline-draft',1,target_route(descriptor['target']),'a'*64,'b'*64,descriptor['service_port'])
    assert app.conf.task_default_queue==KombuPublisher('memory://',queue='review-only').target_queue(message)
    assert descriptor['target']['node_id']not in app.conf.task_default_queue  # hashed composite identity
    app.close()
