from pathlib import Path
from select import select
import subprocess
import sys

import pytest

from server.services.nautilus_bridge.replay.scratch import replay_scratch


def test_replay_retry_reclaims_only_scratch_after_worker_exit(tmp_path):
    report = tmp_path / "orders.csv"
    report.write_text("retained")
    child = subprocess.Popen(
        [sys.executable, "-c", """
from pathlib import Path
import sys
import time
from server.services.nautilus_bridge.replay.scratch import replay_scratch

with replay_scratch(Path(sys.argv[1])) as work:
    pending = work / "partial.parquet"
    pending.write_text("unfinished")
    print(pending, flush=True)
    time.sleep(60)
""", str(tmp_path)],
        stdout=subprocess.PIPE, text=True,
    )
    try:
        assert child.stdout is not None
        assert select([child.stdout], [], [], 5)[0], "worker did not acquire scratch"
        value = child.stdout.readline().strip()
        assert value
        pending = Path(value)
        assert pending.is_file()
        with pytest.raises(RuntimeError, match="still owns"):
            with replay_scratch(tmp_path):
                pytest.fail("retry acquired active scratch")
        assert pending.is_file()
    finally:
        child.kill()
        child.communicate(timeout=5)

    assert pending.is_file()
    with replay_scratch(tmp_path) as retry:
        assert not list(retry.iterdir())
        (retry / "new.parquet").touch()
    assert not retry.exists()
    assert report.read_text() == "retained"


def test_replay_retry_does_not_follow_a_replaced_scratch_directory(tmp_path):
    target = tmp_path / "published"
    target.mkdir()
    report = target / "orders.csv"
    report.write_text("retained")
    (tmp_path / ".nautilus-replay-scratch").symlink_to(target, target_is_directory=True)
    with pytest.raises(OSError):
        with replay_scratch(tmp_path):
            pytest.fail("scratch opened a symlink")
    assert report.read_text() == "retained"
