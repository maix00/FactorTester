from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from tests.benchmarks.package_leomax_phase1 import selected_source, validate_seed
from tests.benchmarks.run_leomax_phase1 import admit_local_context, disk_charge, monitor_command, verify_bundle
from tests.benchmarks.verify_execution_io import verify_cgroup


def test_bundle_verifies_real_files_and_rejects_changed_or_escaped_bytes(tmp_path):
    root = tmp_path / "bundle"
    root.mkdir()
    path = root / "code.py"
    path.write_bytes(b"fixture")
    manifest = {"files": {"code.py": hashlib.sha256(b"fixture").hexdigest()}}
    (root / "bundle-manifest.json").write_text(json.dumps(manifest))
    assert verify_bundle(root) == manifest
    path.write_bytes(b"modified")
    with pytest.raises(ValueError, match="bytes changed"):
        verify_bundle(root)
    manifest["files"] = {"../outside": hashlib.sha256(b"outside").hexdigest()}
    (tmp_path / "outside").write_bytes(b"outside")
    (root / "bundle-manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="escapes"):
        verify_bundle(root)


@pytest.mark.parametrize("endpoint", ["ssh://production", "tcp://127.0.0.1:2375", "npipe:////server/pipe/docker_engine"])
def test_remote_or_unknown_docker_targets_are_never_used(endpoint):
    with pytest.raises(RuntimeError, match="local Docker Desktop"):
        admit_local_context(endpoint, {})


def test_context_and_storage_guards_do_not_reinterpret_targets_or_budgets():
    admit_local_context("npipe:////./pipe/dockerDesktopLinuxEngine", {})
    with pytest.raises(RuntimeError, match="override"):
        admit_local_context("npipe:////./pipe/docker_engine", {"DOCKER_HOST": "ssh://production"})
    assert disk_charge(1000, 900, 500) == 500
    with pytest.raises(RuntimeError, match="reserve"):
        disk_charge(0, 4 * 1024**3, 0)
    command = monitor_command("owned-fixture", "sha256:" + "a" * 64)
    assert "--pull=never" in command and "--network=none" in command and "--memory=32m" in command
    assert command[command.index("--entrypoint=/bin/sh") + 1].startswith("sha256:")


@pytest.mark.parametrize("mutation", ["limit", "swap", "peak", "oom"])
def test_phase1_cgroup_receipt_cannot_hide_resource_failure(mutation):
    before = {"memory_max": 1024**3, "swap_max": 0, "swap_current": 0,
              "memory_peak": 100, "events": {"oom": 0, "oom_kill": 0}}
    assert verify_cgroup(before, before) == before
    after = deepcopy(before)
    if mutation == "limit":
        after["memory_max"] *= 2
    elif mutation == "swap":
        after["swap_current"] = 1
    elif mutation == "peak":
        after["memory_peak"] = after["memory_max"] + 1
    else:
        after["events"]["oom_kill"] = 1
    with pytest.raises(ValueError):
        verify_cgroup(before, after)


def test_packaging_excludes_caches_data_and_private_state(tmp_path):
    assert selected_source("tests/benchmarks/run_leomax_phase1.py")
    assert selected_source("sources/Local/bundle.json")
    for name in ("tests/fixture/account.json", "server/private.env", "tests/raw.parquet"):
        assert not selected_source(name)
    seed = tmp_path / "seed.sqlite"
    with sqlite3.connect(seed) as db:
        db.execute("CREATE TABLE accounts (secret TEXT)")
    with pytest.raises(ValueError, match="unrelated tables"):
        validate_seed(seed)
