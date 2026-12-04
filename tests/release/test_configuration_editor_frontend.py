"""Focused frontend contract: real compiler and draft/i18n/component tests."""
from pathlib import Path
import subprocess

import pytest

from server.manager.web_assets import web_app_static_file


def test_configuration_editor_frontend_contract():
    folder = Path(__file__).resolve().parents[2] / "web" / "app"
    assert (folder / "node_modules" / "@rjsf" / "core").is_dir(), "Run npm ci in web/app before frontend checks"
    result = subprocess.run(["npm", "run", "check"], cwd=folder, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("shell", ["desktop", "mobile"])
def test_manager_serves_current_react_bundles(tmp_path, shell):
    folder = Path(__file__).resolve().parents[2] / "web" / "app"
    compiler = folder / "node_modules" / ".bin" / "esbuild"
    assert compiler.is_file(), "Run npm ci in web/app before frontend checks"
    subprocess.run(
        [str(compiler), f"src/{shell}-entry.tsx", "--bundle", "--minify",
         "--format=iife", "--target=es2020", f"--outfile={tmp_path / (shell + '.js')}"],
        cwd=folder, check=True, capture_output=True, timeout=30,
    )
    for extension in ("js", "css"):
        name = f"{shell}.{extension}"
        served, _ = web_app_static_file(f"vendor/web-app/{name}")
        assert served == (tmp_path / name).read_bytes(), f"Regenerate {name} with npm run build:{shell}"
