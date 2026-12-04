import hashlib
from pathlib import Path
import zipfile

import pytest

from tests.benchmarks.audit_execution_native import inspect_wheel


def make_wheel(tmp_path, *, architecture=62, tag="cp314-cp314-manylinux_2_39_x86_64", facade=b"value=1\n"):
    header = b"\x7fELF\x02\x01" + b"\0" * 12 + architecture.to_bytes(2, "little")
    wheel = tmp_path / "test.whl"
    with zipfile.ZipFile(wheel, "w") as z:
        z.writestr("test.dist-info/WHEEL", "Wheel-Version: 1.0\nTag: " + tag + "\n")
        z.writestr("nautilus_trader/_libnautilus.so", header)
        z.writestr("nautilus_trader/__init__.py", facade)
    return wheel, hashlib.sha256(wheel.read_bytes()).hexdigest()


def test_audit_checks_native_architecture_bytes_and_pinned_python_facade(tmp_path):
    wheel, digest = make_wheel(tmp_path)
    facade = tmp_path / "facade"
    facade.mkdir()
    (facade / "__init__.py").write_bytes(b"value=1\n")
    result = inspect_wheel(wheel, digest, facade)
    assert result["facade_files_verified"] == 1
    assert result["binaries"][0]["bytes"] == 20
    (facade / "__init__.py").write_bytes(b"changed=1\n")
    with pytest.raises(ValueError, match="facade"):
        inspect_wheel(wheel, digest, facade)


@pytest.mark.parametrize("change", ["hash", "architecture", "platform"])
def test_unrelated_native_artifacts_cannot_pass(change, tmp_path):
    wheel, digest = make_wheel(tmp_path, architecture=183 if change == "architecture" else 62,
                               tag="cp314-cp314-macosx_14_0_arm64" if change == "platform" else "cp314-cp314-manylinux_2_39_x86_64")
    with pytest.raises(ValueError):
        inspect_wheel(wheel, "0" * 64 if change == "hash" else digest)


def test_worker_image_consumes_wheels_offline_without_a_manager_or_native_build():
    root = Path(__file__).parent / "fixtures"
    text = (root / "worker-runtime.Dockerfile").read_text()
    assert "FROM python:3.14-slim@sha256:" in text
    assert "RUN --network=none" in text
    assert "--only-binary=:all:" in text and "--no-index" in text
    assert "sha256sum --check checksums.sha256" in text
    assert 'ENTRYPOINT ["python"]' in text
    assert "COPY server server" in text
    assert not any(word in text for word in ["maturin", "cargo build", "wireguard", "manager-entrypoint"])
    ignored = (root / "worker-runtime.Dockerfile.dockerignore").read_text()
    assert ignored.startswith("**\n") and "!vendor/" not in ignored and "!.artifacts/" not in ignored
    public = set((Path(__file__).parents[2] / "deploy/requirements-public-linux.txt").read_text().splitlines())
    requirements = [line for line in (root / "worker-runtime-requirements.txt").read_text().splitlines()
                    if line and not line.startswith("#")]
    assert all(line in public or line in {"pytest==9.0.3", "pyyaml==6.0.3"} for line in requirements)
    assert "pyyaml==6.0.2" not in requirements
    assert not any(name in "\n".join(requirements) for name in ("playwright", "pyright", "akshare"))
