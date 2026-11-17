import pytest

from server.manager import runtime as manager
from server.manager.app import build_parser


@pytest.mark.parametrize(("role", "port"), [("main", 8000), ("feat", 7999)])
def test_fixed_manager_only_routes_or_starts_its_configured_service(tmp_path, monkeypatch, role, port):
    extra = tmp_path / "experiment"
    extra.mkdir()
    state = manager.ManagerState(
        tmp_path, "python", server_role=role, fixed_port=port, fixed_branch=role,
    )
    monkeypatch.setattr(state, "_worktree_entries", lambda: [
        {"worktree": str(tmp_path), "branch": f"refs/heads/{role}"},
        {"worktree": str(extra), "branch": "refs/heads/fix/issue-443-experiment"},
    ])
    old_issue_port = 8443
    monkeypatch.setattr(state, "_port_is_in_use", lambda value: value in {port, old_issue_port})

    assert {item.path: item.port for item in state.worktrees()} == {tmp_path: port, extra: 0}
    assert state.service_ports() == [port]
    assert state.preferred_service_port() == port
    state.service_intents.mark_running(extra, old_issue_port)
    assert state.restore_desired_services() == [
        {"path": str(extra), "port": old_issue_port, "status": "removed"},
    ]
    assert not state.service_intents.services()
    for operation in (state.start, state.restart_api, state.restart_bundle):
        with pytest.raises(RuntimeError, match="only starts its configured fixed service"):
            operation(extra, old_issue_port)
        with pytest.raises(RuntimeError, match="only starts its configured fixed service"):
            operation(tmp_path, old_issue_port)


def test_manager_cli_rejects_retired_extra_service_arguments():
    with pytest.raises(SystemExit) as failure:
        build_parser().parse_args(["--service-port", "8001", "--service-source", "/tmp/old"])
    assert failure.value.code == 2


def test_manager_can_run_fixed_port_from_separate_source(tmp_path, monkeypatch) -> None:
    manager_source = tmp_path / "manager"
    old_source = tmp_path / "old-app"
    manager_source.mkdir()
    old_source.mkdir()
    state = manager.ManagerState(
        manager_source, "python", fixed_port=8000, fixed_branch="main",
        fixed_source=old_source,
    )
    monkeypatch.setattr(state, "_worktree_entries", lambda: [])
    monkeypatch.setattr(state, "_port_is_in_use", lambda port: port == 8000)
    monkeypatch.setattr(
        state, "_revision_for_path",
        lambda path=None: "a" * 40 if path == old_source else "b" * 40,
    )
    fixed = {item.port: item for item in state.worktrees()}[8000]
    assert fixed.path == old_source
    assert fixed.head == "aaaaaaaa"
    monkeypatch.setattr(state, "worktrees", lambda: pytest.fail("fixed service must skip Git worktree discovery"))
    route, = state.local_service_routes()
    assert (route.port, route.branch, route.revision, route.online) == (8000, "main", "a" * 40, True)
    assert state.service_ports() == [8000]
    assert state.preferred_service_port() == 8000

    monkeypatch.setattr(state, "_port_is_in_use", lambda _port: False)
    assert state.local_service_routes(include_offline=False) == []
    assert state.local_service_routes()[0].online is False
    assert state.service_ports() == []
    assert state.preferred_service_port() is None
