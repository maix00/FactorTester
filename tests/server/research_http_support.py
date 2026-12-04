"""Run Manager research HTTP tests against an isolated state."""

from contextlib import contextmanager

import requests

from tests.scripts.test_worktree_manager_client_app import (
    authenticated_state,
    running_manager,
)


@contextmanager
def manager_research_request(directory, *, owner):
    state = authenticated_state(directory)
    state._sessions[state._token_hash("user-token")] = (
        owner, "user", float("inf"),
    )
    with running_manager(state) as base_url, requests.Session() as client:
        def request(method, path, **kwargs):
            return client.request(
                method, base_url + path, timeout=5,
                headers={"Authorization": "Bearer user-token"}, **kwargs,
            )
        yield request
