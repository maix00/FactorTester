"""Own temporary replay files across worker failure and explicit retries."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import shutil
from typing import Iterator


@contextmanager
def replay_scratch(job_dir: Path) -> Iterator[Path]:
    """Use a private work directory with an OS lock released on worker exit."""
    root = job_dir / ".nautilus-replay-scratch"
    root.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("another worker still owns this Job's replay scratch") from exc
        # Only this reserved directory can be reclaimed. Retained artifacts
        # are siblings of the scratch root and are never traversed here.
        try:
            shutil.rmtree("work", dir_fd=fd)
        except FileNotFoundError:
            pass
        os.mkdir("work", mode=0o700, dir_fd=fd)
        try:
            yield root / "work"
        finally:
            shutil.rmtree("work", dir_fd=fd)
    finally:
        os.close(fd)
