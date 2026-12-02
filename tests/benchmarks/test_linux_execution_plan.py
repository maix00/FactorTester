from pathlib import Path

import pytest

from tests.benchmarks.plan_linux_execution_acceptance import expected_inputs, plan, probe_command
from tests.benchmarks.verify_execution_io import run_io_probe


@pytest.fixture
def admitted():
    expected = {"source_revision": "a" * 40, "alpha_revision": "b" * 40,
                "nautilus_revision": "c" * 40, "composition_lock_sha256": "d" * 64,
                "requirements_sha256": "e" * 64, "platform": "linux/amd64", "python_abi": "cp314"}
    image = {"Id": "sha256:" + "f" * 64, "Os": "linux", "Architecture": "amd64",
             "Config": {"Labels": {"org.opencontainers.image.revision": expected["source_revision"],
                                   "org.traderesearch.nautilus.revision": expected["nautilus_revision"]}}}
    receipt = {**expected, "image_id": image["Id"], "extension_sha256": "1" * 64}
    return expected, image, receipt


def test_admission_requires_matching_source_platform_and_native_bytes(admitted):
    expected, image, receipt = admitted
    result = plan(expected, image, receipt)
    assert result["admitted_for_offline_probe"]
    assert result["total_runtime_budget_mib"] == sum(v for k, v in result["budgets_mib"].items() if k != "io_probe")
    assert result["total_runtime_budget_mib"] * 1024**2 < 16466497536
    assert result["production_registration"] is False
    assert plan(expected)["blockers"]


@pytest.mark.parametrize("mutation", ["architecture", "revision", "alpha", "lock", "abi", "image_id", "credentials"])
def test_old_manager_tag_or_unrelated_receipt_cannot_pass(admitted, mutation):
    expected, image, receipt = admitted
    if mutation == "architecture":
        image["Architecture"] = "arm64"
    elif mutation == "revision":
        image["Config"]["Labels"]["org.opencontainers.image.revision"] = "old"
    elif mutation == "credentials":
        image["Config"]["Env"] = ["TR_MANAGER_ENDPOINT=https://production.invalid"]
    else:
        key = {"alpha": "alpha_revision", "lock": "composition_lock_sha256", "abi": "python_abi", "image_id": "image_id"}[mutation]
        receipt[key] = "unrelated"
    assert not plan(expected, image, receipt)["admitted_for_offline_probe"]


def test_probe_never_uses_image_entrypoint_network_or_download(admitted):
    command = probe_command(admitted[1]["Id"], Path("/fixture/tests"), Path("/fixture/receipt.json"))
    for flag in ["--pull=never", "--entrypoint=python", "--network=none", "--read-only",
                 "--memory=1g", "--memory-swap=1g", "--cap-drop=ALL", "--user=1000:1000"]:
        assert flag in command
    assert not any("docker.sock" in item for item in command)
    with pytest.raises(ValueError):
        probe_command("factortester-local-server-manager:latest", Path("tests"), Path("receipt.json"))


def test_worker_subset_has_its_own_frozen_dependency_profile():
    root = Path(__file__).resolve().parents[2]
    public = expected_inputs(root)
    worker = expected_inputs(root, requirements_profile=Path(__file__).parent / "fixtures/worker-runtime-requirements.txt")
    assert worker.pop("requirements_sha256") != public.pop("requirements_sha256")
    assert worker == public


def test_real_cross_process_descriptor_probe_is_small_and_reuses_warm_inodes():
    result = run_io_probe()
    assert result["rows"] == 8193
    assert result["producer_pid_differs"]
    assert result["readonly_descriptors"] and result["warm_inodes_reused"]


def test_acceptance_overlay_is_offline_and_does_not_compile_or_launch_managed_services():
    dockerfile = Path(__file__).parent / "fixtures/execution-runtime.Dockerfile"
    text = dockerfile.read_text()
    assert "FROM ${BASE_IMAGE}" in text
    assert "RUN --network=none" in text
    assert "sha256sum --check checksums.sha256" in text
    assert "--no-index" in text
    assert 'ENTRYPOINT ["python"]' in text
    assert "USER 1000:1000" in text
    assert "maturin build" not in text and "cargo build" not in text
    assert "manager-entrypoint" not in text and "wireguard" not in text.lower()
    ignored = Path(str(dockerfile) + ".dockerignore").read_text().splitlines()
    assert ignored == ["**", "!tests/", "!tests/**/", "!tests/**/*.py"]
