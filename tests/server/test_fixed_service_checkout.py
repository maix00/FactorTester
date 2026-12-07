from server.manager.state.worktrees import WorktreeStateMixin


def test_fixed_service_uses_manager_release_even_when_feat_has_a_worktree(tmp_path):
    class State(WorktreeStateMixin):
        repo = tmp_path / "release"
        fixed_source = repo
        fixed_port = 7999
        fixed_branch = "feat"
        server_role = "feat"

        def _worktree_entries(self):
            return [
                {"worktree": str(tmp_path / "root"), "branch": "refs/heads/feat", "HEAD": "old"},
                {"worktree": str(self.repo), "branch": "refs/heads/main", "HEAD": "new"},
            ]

    owners = [item for item in State().worktrees() if item.port == 7999]
    assert len(owners) == 1
    assert owners[0].path == State.repo
    assert owners[0].head == "new"


def test_fixed_service_keeps_manager_checkout_separate_from_execution_source(tmp_path):
    class State(WorktreeStateMixin):
        repo = tmp_path / "manager-release"
        fixed_source = tmp_path / "business-release"
        fixed_port = 8000
        fixed_branch = "main"
        server_role = "main"
        def _worktree_entries(self):
            return [
                {"worktree": str(self.repo), "branch": "refs/heads/main", "HEAD": "control-head"},
                {"worktree": str(self.fixed_source), "branch": "refs/heads/feat", "HEAD": "service-head"},
            ]
    entries = State().worktrees()
    owners = [item for item in entries if item.port == 8000]
    assert len(owners) == 1
    assert owners[0].path == State.fixed_source
    assert owners[0].branch == "main"
    assert owners[0].head == "service-"
    assert next(item for item in entries if item.path == State.repo).port == 0
