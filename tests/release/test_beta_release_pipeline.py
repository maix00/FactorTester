from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest

from scripts.release import assets, beta
from scripts.release.beta import DEFAULT_IDENTITY, publish_beta_files


def test_default_runtime_cache_reuses_legacy_cache_without_creating_one(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    canonical = tmp_path / 'Library/Caches/TradeResearch/release-runtime'
    legacy = tmp_path / 'Library/Caches/FactorTester/release-runtime'
    assert assets.default_runtime_cache() == canonical
    assert not legacy.exists()
    legacy.mkdir(parents=True)
    assert assets.default_runtime_cache() == legacy
    canonical.mkdir(parents=True)
    assert assets.default_runtime_cache() == canonical


def _runtime_repo(root: Path) -> Path:
    for relative in (
        "tools/cli/pyproject.toml",
        "tools/cli/tools/app.py",
        "skills/traderesearch-research-skill/SKILL.md",
    ):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(relative)
    client = root / "tools/cli"
    (client / "__init__.py").write_text("", encoding="utf-8")
    (client / "pyproject.toml").write_text(
        """
[tool.setuptools]
packages = ["tools.cli"]

[tool.setuptools.package-dir]
"tools.cli" = "."
""",
        encoding="utf-8",
    )
    return root


def _external_client_assets(root: Path) -> tuple[Path, Path]:
    sources = root / "client-sources"
    source = sources / "Tiger/source.json"
    source.parent.mkdir(parents=True)
    source.write_text('{"source_id":"tiger-test"}\n', encoding="utf-8")
    adapters = root / "client-adapters"
    builder = adapters / "vibe-trading/build_archive.py"
    builder.parent.mkdir(parents=True)
    builder.write_text("# external client builder\n", encoding="utf-8")
    return sources, adapters


def test_runtime_cache_key_ignores_swift_and_changes_for_cli(tmp_path: Path) -> None:
    repo = _runtime_repo(tmp_path / "repo")
    sources, adapters = _external_client_assets(tmp_path / "external")
    first = assets.runtime_input_digest(repo)
    swift = repo / "apple/Sources/View.swift"
    swift.parent.mkdir(parents=True)
    swift.write_text("struct View {}")
    assert assets.runtime_input_digest(repo) == first
    docs = repo / "tools/cli/docs/guide.md"
    docs.parent.mkdir()
    docs.write_text("changed documentation")
    tests = repo / "tools/cli/tests/test_app.py"
    tests.parent.mkdir()
    tests.write_text("changed test")
    assert assets.runtime_input_digest(repo) == first
    (repo / "tools/cli/tools/app.py").write_text("changed")
    assert assets.runtime_input_digest(repo) != first
    external_first = assets.runtime_input_digest(
        repo, client_sources_root=sources, client_adapters_root=adapters,
    )
    source_file = sources / "Tiger/source.json"
    source_file.write_text('{"source_id":"changed"}\n', encoding="utf-8")
    assert assets.runtime_input_digest(
        repo, client_sources_root=sources, client_adapters_root=adapters,
    ) != external_first


def test_runtime_cache_key_includes_cli_command_modules(tmp_path: Path) -> None:
    repo = _runtime_repo(tmp_path / "repo")
    first = assets.runtime_input_digest(repo)
    command = repo / "tools/cli/commands/client_release.py"
    command.parent.mkdir(parents=True)
    command.write_text("changed command")
    assert assets.runtime_input_digest(repo) != first


def test_runtime_cache_key_includes_embedded_skill_and_build_recipe(tmp_path: Path) -> None:
    repo = _runtime_repo(tmp_path / "repo")
    recipe = repo / "scripts/release/assets.py"
    recipe.parent.mkdir(parents=True)
    recipe.write_text("build recipe")
    first = assets.runtime_input_digest(repo)
    (repo / "skills/traderesearch-research-skill/SKILL.md").write_text("updated skill")
    second = assets.runtime_input_digest(repo)
    assert second != first
    recipe.write_text("updated recipe")
    assert assets.runtime_input_digest(repo) != second


def test_runtime_cache_key_tracks_reused_host_node_binary(tmp_path, monkeypatch) -> None:
    repo = _runtime_repo(tmp_path / "repo")
    site_packages = tmp_path / "host-site-packages"
    node = site_packages / "nodejs_wheel/bin/node"
    node.parent.mkdir(parents=True)
    node.write_bytes(b"node build one")
    node.chmod(0o755)

    class Distribution:
        def __init__(self, version, files):
            self.version = version
            self.files = [Path(path) for path in files]

        def locate_file(self, path):
            return site_packages / str(path)

    distributions = {
        "pyright": Distribution("1.1.411", ["pyright/__init__.py"]),
        "nodejs-wheel-binaries": Distribution(
            "24.16.0", ["nodejs_wheel/bin/node"]
        ),
    }
    monkeypatch.setattr(assets.sysconfig, "get_path", lambda _name: str(site_packages))
    monkeypatch.setattr(
        assets.metadata, "distribution", lambda name: distributions[name]
    )

    first = assets.runtime_input_digest(repo)
    node.write_bytes(b"node build two")
    assert assets.runtime_input_digest(repo) != first


def test_release_venv_reuses_host_pyright_and_node_distribution(
    tmp_path, monkeypatch
) -> None:
    site_packages = tmp_path / "host-site-packages"
    (site_packages / "pyright").mkdir(parents=True)
    (site_packages / "pyright/__init__.py").write_text("# Pyright\n")
    (site_packages / "pyright-1.1.411.dist-info").mkdir()
    (site_packages / "pyright-1.1.411.dist-info/METADATA").write_text(
        "Name: pyright\nVersion: 1.1.411\n"
    )
    node = site_packages / "nodejs_wheel/bin/node"
    node.parent.mkdir(parents=True)
    node.write_bytes(b"node executable")
    node.chmod(0o755)
    (site_packages / "nodejs_wheel/__pycache__").mkdir()
    (site_packages / "nodejs_wheel/__pycache__/cache.pyc").write_bytes(b"cache")
    (site_packages / "nodejs_wheel_binaries-24.16.0.dist-info").mkdir()
    (site_packages / "nodejs_wheel_binaries-24.16.0.dist-info/METADATA").write_text(
        "Name: nodejs-wheel-binaries\nVersion: 24.16.0\n"
    )

    class Distribution:
        def __init__(self, version, files):
            self.version = version
            self.files = [Path(path) for path in files]

        def locate_file(self, path):
            return site_packages / str(path)

    distributions = {
        "pyright": Distribution(
            "1.1.411",
            [
                "pyright/__init__.py",
                "pyright-1.1.411.dist-info/METADATA",
                "../../../bin/pyright",
            ],
        ),
        "nodejs-wheel-binaries": Distribution(
            "24.16.0",
            [
                "nodejs_wheel/bin/node",
                "nodejs_wheel/__pycache__/cache.pyc",
                "nodejs_wheel_binaries-24.16.0.dist-info/METADATA",
            ],
        ),
    }
    monkeypatch.setattr(assets.sysconfig, "get_path", lambda _name: str(site_packages))
    monkeypatch.setattr(
        assets.metadata, "distribution", lambda name: distributions[name]
    )
    environment = tmp_path / "venv"
    destination = environment / "lib/python3.14/site-packages"
    destination.mkdir(parents=True)

    assert assets._seed_release_environment_from_host(environment)
    assert (destination / "pyright/__init__.py").is_file()
    assert (destination / "pyright-1.1.411.dist-info/METADATA").is_file()
    assert (destination / "nodejs_wheel/bin/node").stat().st_mode & 0o111
    assert (destination / "nodejs_wheel_binaries-24.16.0.dist-info/METADATA").is_file()
    assert not (destination / "nodejs_wheel/__pycache__").exists()


def test_runtime_uses_one_frozen_binary_and_a_script_entrypoint() -> None:
    source = (Path(__file__).resolve().parents[2] / "scripts/release/assets.py").read_text()
    assert "RUNTIME_CACHE_SCHEMA = 10" in source
    assert "TRADERESEARCH_ENTRYPOINT" in source
    assert '"--collect-data",\n                "tools.cli.release"' in source
    assert "manager_launcher.write_text" in source
    assert 'shutil.copy2(frozen_binary, bin_dir / "traderesearch")' in source


def test_cached_runtime_is_reused_with_a_fresh_release_receipt(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repo = _runtime_repo(tmp_path / "repo")
    sources, adapters = _external_client_assets(tmp_path / "external")
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    cache = tmp_path / 'Library/Caches/FactorTester/release-runtime'
    canonical_cache = tmp_path / 'Library/Caches/TradeResearch/release-runtime'
    canonical_cache.mkdir(parents=True)
    key = assets.runtime_input_digest(
        repo, client_sources_root=sources, client_adapters_root=adapters,
    )
    frozen = cache / key / "bin/traderesearch"
    frozen.parent.mkdir(parents=True)
    frozen.write_bytes(b"cached executable")
    frozen.chmod(0o755)
    manager = cache / key / "bin/traderesearch-manager"
    manager.write_bytes(b"cached executable")
    manager.chmod(0o755)
    renderer = cache / key / "bin/traderesearch-report-renderer"
    renderer.write_bytes(b"cached executable")
    renderer.chmod(0o755)
    adapter = cache / key / "adapters/vibe-trading-adapter.zip"
    adapter.parent.mkdir()
    adapter.write_bytes(b"cached adapter")
    skill = cache / key / "skills/traderesearch-research-skill/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: traderesearch-research-skill\n---\n")
    cached_source = cache / key / "sources/Tiger/source.json"
    cached_source.parent.mkdir(parents=True)
    cached_source.write_text('{"source_id":"tiger-test"}\n', encoding="utf-8")
    assets._write_cache_descriptor(cache / key, key)
    app = tmp_path / "FTClient.app"
    legacy = app / 'Contents/Resources/FactorTester'
    legacy.mkdir(parents=True)
    (legacy / 'old-runtime').write_text('old')

    monkeypatch.setattr(
        assets.subprocess, "run",
        lambda *_args, **_kwargs: pytest.fail("cache hit rebuilt runtime"),
    )
    receipt = assets.embed_client_runtime(
        repo, app, version="bundle-b2-r" + "a" * 40,
        source_revision="a" * 40, cache_dir=canonical_cache,
        client_sources_root=sources, client_adapters_root=adapters,
    )

    value = json.loads(receipt.read_text())
    assert value["runtime_input_sha256"] == key
    assert value["source_revision"] == "a" * 40
    assert not legacy.exists()
    assert (
        app / "Contents/Resources/TradeResearch/bin/traderesearch"
    ).read_bytes() == b"cached executable"


def test_runtime_receipt_rejects_short_source_revision(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="full 40-character Git revision"):
        assets.embed_client_runtime(
            tmp_path / "repo",
            tmp_path / "FTClient.app",
            version="bundle-b1-rshort",
            source_revision="fb35e13c",
        )


def test_beta_publish_writes_digest_asset_before_atomic_manifest(
    tmp_path: Path,
) -> None:
    dmg = tmp_path / "release.dmg"
    dmg.write_bytes(b"new beta")
    digest = sha256(dmg.read_bytes()).hexdigest()
    root = tmp_path / "channels"
    root.mkdir()
    (root / "beta.json").write_text('{"old":true}\n')
    manifest = {"schema_version": 1, "sha256": digest}

    asset, channel = publish_beta_files(
        dmg=dmg, manifest=manifest, release_root=root,
    )

    assert asset == root / "assets/beta" / f"{digest}.dmg"
    assert asset.read_bytes() == b"new beta"
    assert json.loads(channel.read_text()) == manifest
    assert not list(root.rglob("*.staging"))


def test_manifest_failure_keeps_old_channel_but_retains_safe_asset(
    tmp_path: Path, monkeypatch,
) -> None:
    dmg = tmp_path / "release.dmg"
    dmg.write_bytes(b"new beta")
    root = tmp_path / "channels"
    root.mkdir()
    channel = root / "beta.json"
    channel.write_text('{"old":true}\n')
    monkeypatch.setattr(
        beta, "write_update_manifest",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("signing write failed")
        ),
    )
    with pytest.raises(RuntimeError, match="signing write"):
        publish_beta_files(
            dmg=dmg, manifest={"schema_version": 1}, release_root=root,
        )
    assert json.loads(channel.read_text()) == {"old": True}
    assert len(list((root / "assets/beta").glob("*.dmg"))) == 1


def test_beta_release_identity_is_stable_and_not_adhoc() -> None:
    assert DEFAULT_IDENTITY == "FTClient Beta Release"
    assert DEFAULT_IDENTITY != "-"
    publisher = (
        Path(__file__).resolve().parents[2] / "scripts/release/beta.py"
    ).read_text()
    assert "/Applications" not in publisher
    assert "update_application" not in publisher


def test_cli_has_no_second_application_updater() -> None:
    root = Path(__file__).resolve().parents[2] / "tools/cli/release"
    assert not (root / "app_update.py").exists()
    control = (root / "app_update_control.py").read_text()
    assert "def _update_open_command" in control
    assert 'return ["open", url]' in control
    for forbidden in ("hdiutil", "codesign", "copytree"):
        assert forbidden not in control


def test_incomplete_or_corrupt_runtime_cache_is_rejected(tmp_path: Path) -> None:
    cached = tmp_path / "cache"
    cli = cached / "bin/traderesearch"
    cli.parent.mkdir(parents=True)
    cli.write_bytes(b"only one executable")
    assert assets._valid_runtime_cache(cached, "a" * 64) is False
    manager = cached / "bin/traderesearch-manager"
    manager.write_bytes(b"manager")
    manager.chmod(0o755)
    renderer = cached / "bin/traderesearch-report-renderer"
    renderer.write_bytes(b"renderer")
    adapter = cached / "adapters/vibe-trading-adapter.zip"
    adapter.parent.mkdir()
    adapter.write_bytes(b"adapter")
    assets._write_cache_descriptor(cached, "a" * 64)
    cli.write_bytes(b"corrupt")
    assert assets._valid_runtime_cache(cached, "a" * 64) is False
