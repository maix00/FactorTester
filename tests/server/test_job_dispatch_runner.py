from __future__ import annotations

import pytest
from amqp.exceptions import MessageNacked

from server.jobs.dispatch import DispatchMessage, DispatchOutbox
from server.jobs.dispatch.dispatcher import DispatchRunner


def _message(job_id: str = "job-1") -> DispatchMessage:
    return DispatchMessage(
        job_id=job_id,
        attempt=1,
        deployment_id="remote-main",
        run_spec_hash="a" * 64,
        job_spec_hash="b" * 64,
        service_port=8001,
    )


class _Publisher:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.messages: list[DispatchMessage] = []

    def publish(self, message: DispatchMessage) -> None:
        if self.fail:
            raise ConnectionError("broker unavailable")
        self.messages.append(message)


def test_runner_publishes_then_marks_sent(tmp_path):
    outbox = DispatchOutbox(tmp_path / "jobs.db")
    outbox.enqueue(_message(), now=100.0)
    publisher = _Publisher()
    result = DispatchRunner(outbox, publisher).run_once(limit=1)
    assert result == {"claimed": 1, "sent": 1, "failed": 0, "deferred": 0}
    assert publisher.messages == [_message()]
    assert outbox.get(("job-1", 1)).status == "sent"


def test_runner_failure_backs_off_not_sent(tmp_path):
    outbox = DispatchOutbox(tmp_path / "jobs.db", max_attempts=2)
    outbox.enqueue(_message(), now=100.0)
    result = DispatchRunner(outbox, _Publisher(fail=True)).run_once(limit=1)
    assert result["failed"] == 1
    record = outbox.get(("job-1", 1))
    assert record.status == "failed"
    assert record.attempts == 1


def test_preflight_failure_does_not_claim_or_publish(tmp_path):
    import pytest

    outbox = DispatchOutbox(tmp_path / "jobs.db")
    outbox.enqueue(_message(), now=100.0)

    def unavailable() -> None:
        raise RuntimeError("no Nautilus executor")

    publisher = _Publisher()
    with pytest.raises(RuntimeError):
        DispatchRunner(outbox, publisher, preflight=unavailable).run_once(limit=1)
    assert publisher.messages == []
    assert outbox.get(("job-1", 1)).status == "pending"
    assert outbox.get(("job-1", 1)).attempts == 0


def test_kombu_publisher_uses_celery_protocol_and_target_queue(monkeypatch):
    import celery

    from server.jobs.dispatch.dispatcher import KombuPublisher

    captured = {}

    class FakeApp:
        def __init__(self, name, broker, **options):
            captured["broker"] = broker
            captured["options"] = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            captured["closed"] = True

        def send_task(self, task, **kwargs):
            captured["task"] = task
            captured["kwargs"] = kwargs

    monkeypatch.setattr(celery, "Celery", FakeApp)
    publisher = KombuPublisher("amqp://guest:guest@localhost//", queue="factortester.jobs")
    message = _message("job-publish")
    publisher.publish(message)
    assert captured["task"] == "factortester.execute_job"
    kwargs = captured["kwargs"]
    assert kwargs["queue"].name == "factortester.jobs.remote-main.8001"
    assert kwargs["routing_key"] == "factortester.jobs.remote-main.8001"
    assert kwargs["exchange"].name == "factortester"
    assert kwargs["serializer"] == "json"
    assert captured["options"]["broker_transport_options"] == {"confirm_publish": True, "read_timeout": publisher.confirm_timeout, "write_timeout": publisher.confirm_timeout}
    assert captured["options"]["broker_connection_timeout"] == publisher.confirm_timeout
    assert kwargs["confirm_timeout"] == publisher.confirm_timeout
    assert kwargs["delivery_mode"] == 2 and kwargs["mandatory"] is True
    assert kwargs["queue"].durable is True and kwargs["exchange"].durable is True
    assert captured["closed"] is True


def test_offline_target_is_deferred_not_published(tmp_path):
    outbox = DispatchOutbox(tmp_path / "jobs.db")
    outbox.enqueue(_message("job-offline"), now=100.0)
    publisher = _Publisher()
    runner = DispatchRunner(
        outbox, publisher, target_online=lambda deployment, port: False,
    )
    result = runner.run_once(limit=1)
    assert result["deferred"] == 1
    assert publisher.messages == []
    row = outbox.get(("job-offline", 1))
    assert row.status == "pending"
    assert row.attempts == 0


@pytest.mark.parametrize('failure', [TimeoutError('confirmation timed out'), MessageNacked('broker nack')])
def test_unconfirmed_publication_never_marks_outbox_sent(tmp_path, monkeypatch, failure):
    import celery
    from server.jobs.dispatch.dispatcher import KombuPublisher
    closed = []

    class BrokerFailure:
        def __init__(self, *args, **kwargs):
            assert kwargs['broker_transport_options']['confirm_publish'] is True
        def __enter__(self): return self
        def __exit__(self, *args): closed.append(True)
        def send_task(self, *args, **kwargs): raise failure

    monkeypatch.setattr(celery, 'Celery', BrokerFailure)
    outbox = DispatchOutbox(tmp_path/'jobs.sqlite')
    outbox.enqueue(_message('unconfirmed'))
    result = DispatchRunner(outbox, KombuPublisher('amqp://isolated.invalid//')).run_once()
    assert result['failed'] == 1 and result['sent'] == 0
    row = outbox.get(('unconfirmed', 1))
    assert row.status == 'failed' and row.attempts == 1
    assert closed == [True]


def test_planning_publication_also_waits_for_broker_confirmation(monkeypatch):
    import celery
    from server.jobs.dispatch.dispatcher import KombuPublisher
    sent = []
    class App:
        def __init__(self, *args, **kwargs):
            assert kwargs['broker_transport_options'] == {'confirm_publish': True, 'read_timeout': 3.5, 'write_timeout': 3.5}
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def send_task(self, task, **kwargs):
            assert kwargs['confirm_timeout'] == 3.5
            sent.append(task)
    monkeypatch.setattr(celery, 'Celery', App)
    KombuPublisher('amqp://isolated.invalid//', confirm_timeout=3.5).publish_plan(_message())
    assert sent == ['factortester.jobs.plan']


@pytest.mark.parametrize('value', [0, -1, float('inf'), float('nan')])
def test_publisher_rejects_unbounded_or_invalid_confirmation_timeout(value):
    from server.jobs.dispatch.dispatcher import KombuPublisher
    with pytest.raises(ValueError, match='finite and positive'):
        KombuPublisher('amqp://isolated.invalid//', confirm_timeout=value)


def test_celery_applies_confirm_options_to_actual_amqp_connection_without_connecting():
    from celery import Celery
    with Celery('confirm-configuration-check', broker='amqp://isolated.invalid//',
                broker_transport_options={'confirm_publish': True, 'read_timeout': 2.5, 'write_timeout': 2.5}, broker_connection_timeout=2.5) as app:
        with app.connection_for_write() as connection:
            assert connection.transport_options == {'confirm_publish': True, 'read_timeout': 2.5, 'write_timeout': 2.5}
            assert connection.connect_timeout == 2.5
            assert connection.connected is False


def test_outbox_remains_publishing_until_confirmed_send_returns(tmp_path, monkeypatch):
    import celery
    from server.jobs.dispatch.dispatcher import KombuPublisher
    outbox=DispatchOutbox(tmp_path/'jobs.sqlite')
    outbox.enqueue(_message('confirmed'))
    observed=[]
    class ConfirmingApp:
        def __init__(self,*args,**kwargs):
            assert kwargs['broker_transport_options']['confirm_publish'] is True
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def send_task(self,*args,**kwargs):
            observed.append(outbox.get(('confirmed',1)).status)
            assert observed[-1]=='publishing'
            # Return represents the successful blocking confirmation boundary.
    monkeypatch.setattr(celery,'Celery',ConfirmingApp)
    result=DispatchRunner(outbox,KombuPublisher('amqp://isolated.invalid//')).run_once()
    assert observed==['publishing']
    assert result['sent']==1 and outbox.get(('confirmed',1)).status=='sent'
