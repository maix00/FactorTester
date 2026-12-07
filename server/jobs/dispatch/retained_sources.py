"""Keep verified retained sources scoped to exactly one dispatched attempt."""
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar

_verified_attempt = ContextVar('verified_retained_source_attempt', default=None)


@contextmanager
def repository_source_scope(repository, record):
    """Mark only the repository context after its input validation has succeeded."""
    retained = getattr(repository, 'source_context', None)
    context = retained(record) if retained is not None else nullcontext()
    with context:
        identity = (record.job_id, record.attempt, record.owner) if retained is not None else None
        token = _verified_attempt.set(identity)
        try:
            yield
        finally:
            _verified_attempt.reset(token)


def factor_source_scope(payload, *, owner):
    """Preserve a matching repository context; otherwise open an isolated scope.

    This decision uses a process-local marker, never a serialized trust flag.
    Dispatch supplies job_id/attempt/owner from its validated durable record.
    """
    from server.services.factor_registry import transient_factor_source_scope

    attempt = payload.get('attempt')
    identity = (payload.get('job_id'), attempt, owner)
    if type(attempt) is int and attempt > 0 and _verified_attempt.get() == identity:
        return nullcontext()
    return transient_factor_source_scope(
        str(payload.get('transient_factor_source_scope_id') or ''), owner=owner,
    )
