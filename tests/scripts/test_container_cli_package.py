"""Exercise the actual container COPY closure without a checkout on sys.path."""

import compileall
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tomllib

import pytest


ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("deployment,stage", [
    ("factortester-public", "traderesearch-cli-builder"),
    ("factortester-server", "traderesearch-local-cli-builder"),
])
def test_container_cli_source_free_copy_closure(tmp_path, deployment, stage):
    dockerfile = ROOT / "deploy/docker" / deployment / "FactorTester.Dockerfile"
    lines = dockerfile.read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.endswith(" AS " + stage))
    runtime = tmp_path / "runtime"
    for line in lines[start + 1:]:
        if line.startswith("FROM "):
            break
        if not line.startswith("COPY "):
            continue
        _, source, destination = shlex.split(line)
        if not destination.startswith("/runtime/"):
            continue
        target = runtime / destination.removeprefix("/runtime/")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(ROOT / source, target,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    manifest = tomllib.loads((ROOT / "tools/cli/pyproject.toml").read_text())
    packages = manifest["tool"]["setuptools"]["packages"]
    expected = {name.split(".")[1] for name in packages if name.startswith("tools.")}
    assert {path.name for path in (runtime / "tools").iterdir()} == expected
    assert compileall.compile_dir(runtime, quiet=1, legacy=True)
    for source in runtime.rglob("*.py"):
        source.unlink()
    for cache in runtime.rglob("__pycache__"):
        shutil.rmtree(cache)
    assert not list(runtime.rglob("*.py"))

    probe = """
import importlib, sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
module = importlib.import_module(sys.argv[2])
command = getattr(module, sys.argv[3])
command.main(args=sys.argv[4:], prog_name='traderesearch', standalone_mode=False)
for name, loaded in tuple(sys.modules.items()):
    if name.startswith('tools.') and getattr(loaded, '__file__', None):
        assert Path(loaded.__file__).resolve().is_relative_to(root), name
assert not any(name == 'server' or name.startswith('server.') for name in sys.modules)
"""
    commands = (
        ("tools.cli.app", "cli", "--help"),
        ("tools.cli.app", "cli", "strategy", "template", "list", "--json"),
        ("tools.cli.manager.commands", "manager", "--help"),
    )
    outputs = []
    for command in commands:
        result = subprocess.run(
            [sys.executable, "-I", "-c", probe, str(runtime), *command],
            cwd=tmp_path, capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stderr
        outputs.append(result.stdout)
    assert "TradeResearch CLI" in outputs[0]
    assert json.loads(outputs[1])
    assert "7998/7997" in outputs[2]
