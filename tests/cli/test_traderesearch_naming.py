"""Canonical CLI names share config, cookies and the verified release runtime."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner
from tools.cli import http


@pytest.fixture(autouse=True)
def isolated_names(monkeypatch):
    for prefix in ('TRADERESEARCH_', 'FACTORTESTER_'):
        for name in ('CONFIG', 'HOME', 'STREAM_TIMEOUT', 'MANAGER_CONFIG', 'MANAGER_TOKEN'):
            monkeypatch.delenv(prefix + name, raising=False)


def test_canonical_help_and_welcome():
    from tools.cli.app import cli
    from tools.cli.manager_app import manager_cli
    from tools.cli.core.display import print_home_welcome
    for command in (cli, manager_cli):
        result = CliRunner().invoke(command, ['--help'])
        assert result.exit_code == 0, result.output
        assert 'TradeResearch' in result.output and 'FactorTester' not in result.output
    cli_help = CliRunner().invoke(cli, ['--help']).output
    assert 'traderesearch configure' in cli_help
    assert 'factortester configure' not in cli_help
    with CliRunner().isolation() as streams:
        print_home_welcome()
        assert b'TradeResearch CLI' in streams[0].getvalue()


def test_canonical_environment_selects_one_state_authority(monkeypatch, tmp_path):
    legacy = tmp_path / 'old'; canonical = tmp_path / 'new'
    monkeypatch.setenv('FACTORTESTER_HOME', str(legacy))
    assert http.cookie_path() == legacy / 'cookies.lwp'
    monkeypatch.setenv('TRADERESEARCH_HOME', str(canonical))
    assert http.cookie_path() == canonical / 'cookies.lwp'
    assert http.state_path() == canonical / 'state.json'
    old_config = legacy / 'explicit.json'
    new_config = canonical / 'explicit.json'
    monkeypatch.setenv('FACTORTESTER_CONFIG', str(old_config))
    monkeypatch.setenv('TRADERESEARCH_CONFIG', str(new_config))
    http.save_config(http.ClientConfig('https://manager.example:7998'))
    assert http.config_path() == new_config
    assert http.load_config().base_url == 'https://manager.example:7998'
    assert not legacy.exists()
    assert http.cookie_path_for('https://manager.example:7998').parent == canonical / 'cookies'
    assert http.native_selection_path() == canonical / 'explicit.native.json'


def test_existing_credentials_are_not_moved_or_copied(monkeypatch, tmp_path):
    monkeypatch.setattr(http, 'DEFAULT_HOME', tmp_path / '.traderesearch')
    monkeypatch.setattr(http, 'LEGACY_HOME', tmp_path / '.factortester')
    home = http.LEGACY_HOME; home.mkdir()
    path = home / 'cookies.lwp'; path.write_text('old cookie state')
    before = path.stat().st_ino
    assert http.cookie_path() == path and path.stat().st_ino == before
    assert not (tmp_path / '.traderesearch').exists()
    with pytest.raises(FileNotFoundError, match='TradeResearch.*traderesearch configure'):
        http.load_config()


def test_cli_home_new_install_alias_and_conflict(monkeypatch, tmp_path):
    from tools.cli.manager.config import manager_config_path
    canonical = tmp_path / '.traderesearch'
    legacy = tmp_path / '.factortester'
    monkeypatch.setattr(http, 'DEFAULT_HOME', canonical)
    monkeypatch.setattr(http, 'LEGACY_HOME', legacy)
    assert http.cookie_path() == canonical / 'cookies.lwp'
    assert manager_config_path() == canonical / 'manager.json'
    canonical.mkdir()
    legacy.symlink_to(canonical, target_is_directory=True)
    assert http.cookie_path() == canonical / 'cookies.lwp'
    assert manager_config_path() == canonical / 'manager.json'
    legacy.unlink()
    legacy.mkdir()
    with pytest.raises(RuntimeError, match='directories conflict'):
        http.cookie_path()
    with pytest.raises(RuntimeError, match='directories conflict'):
        manager_config_path()


def test_stream_timeout_new_name_has_precedence(monkeypatch):
    session = SimpleNamespace(timeout=30)
    monkeypatch.setenv('FACTORTESTER_STREAM_TIMEOUT', '100')
    assert http.HttpSession._stream_timeout(session) == 100
    monkeypatch.setenv('TRADERESEARCH_STREAM_TIMEOUT', '200')
    assert http.HttpSession._stream_timeout(session) == 200
    monkeypatch.setenv('TRADERESEARCH_STREAM_TIMEOUT', 'invalid')
    assert http.HttpSession._stream_timeout(session) == http.DEFAULT_STREAM_TIMEOUT


def test_canonical_stable_launchers_reuse_single_verified_runtime(tmp_path):
    from tools.cli.release.materialize import install_stable_launchers, stable_launchers_are_current
    import json, subprocess
    root = tmp_path / 'client'
    root.mkdir(); (root / 'current.json').write_text(json.dumps({'version': '1.2.3'}))
    runtime = root / 'releases/1.2.3/runtime/standalone/bin'
    runtime.mkdir(parents=True)
    for command in ('factortester', 'factortester-manager'):
        script = runtime / command
        script.write_text('#!/bin/sh\nprintf "%s\\n" "$1"\n')
        script.chmod(0o755)
    install_stable_launchers(root)
    assert stable_launchers_are_current(root)
    for command in ('traderesearch', 'traderesearch-manager'):
        result = subprocess.run([str(root / 'bin' / command), 'same-runtime'], capture_output=True, text=True)
        assert result.returncode == 0 and result.stdout.strip() == 'same-runtime'
    assert not (root / 'bin' / 'factortester').exists()
    assert not (root / 'bin' / 'factortester-manager').exists()
    assert sorted(path.name for path in runtime.iterdir()) == ['factortester', 'factortester-manager']


def test_activation_removes_only_generated_legacy_cli_aliases(tmp_path):
    import json
    from tools.cli.release.materialize import (
        _legacy_environment_script,
        _legacy_launcher,
        install_stable_launchers,
    )

    root = tmp_path / 'client'
    version = '1.2.3'
    root.mkdir()
    (root / 'current.json').write_text(json.dumps({'version': version}))
    release = root / 'releases' / version
    for runtime in ('standalone', 'python'):
        (release / 'runtime' / runtime / 'bin').mkdir(parents=True)
    bin_root = root / 'bin'
    bin_root.mkdir()
    for command in ('factortester', 'factortester-manager'):
        (bin_root / command).write_text(
            _legacy_launcher(root, version, command),
        )
    (bin_root / 'factortester-env.sh').write_text(
        _legacy_environment_script(root),
    )

    install_stable_launchers(root)

    assert not (bin_root / 'factortester').exists()
    assert not (bin_root / 'factortester-manager').exists()
    assert not (bin_root / 'factortester-env.sh').exists()
    assert (bin_root / 'traderesearch').is_file()
    assert (bin_root / 'traderesearch-manager').is_file()
    assert (bin_root / 'traderesearch-env.sh').is_file()


def test_activation_refuses_to_delete_user_owned_legacy_name(tmp_path):
    import json
    from tools.cli.release.materialize import install_stable_launchers

    root = tmp_path / 'client'
    root.mkdir()
    (root / 'current.json').write_text(json.dumps({'version': '1.2.3'}))
    target = root / 'bin' / 'factortester'
    target.parent.mkdir()
    target.write_text('#!/bin/sh\n# user-owned file\n')

    with pytest.raises(ValueError, match='non-generated legacy CLI launcher'):
        install_stable_launchers(root)

    assert target.read_text() == '#!/bin/sh\n# user-owned file\n'


def test_manager_reuses_canonical_config_resolver_and_existing_credential_key(monkeypatch,tmp_path):
    from tools.cli.manager import config as manager
    monkeypatch.setenv('TRADERESEARCH_HOME',str(tmp_path))
    assert manager.manager_config_path()==tmp_path/'manager.json'
    monkeypatch.setenv('FACTORTESTER_MANAGER_CONFIG',str(tmp_path/'old.json'))
    monkeypatch.setenv('TRADERESEARCH_MANAGER_CONFIG',str(tmp_path/'new.json'))
    assert manager.manager_config_path()==tmp_path/'new.json'
    monkeypatch.setenv('FACTORTESTER_MANAGER_TOKEN','legacy-fixture')
    monkeypatch.setenv('TRADERESEARCH_MANAGER_TOKEN','canonical-fixture')
    store=manager.ManagerCredentialStore(manager.ManagerConfig('https://manager.example:7998'))
    assert store.read()=='canonical-fixture'
    monkeypatch.delenv('TRADERESEARCH_MANAGER_TOKEN')
    assert store.read()=='legacy-fixture'
    assert manager.KEYCHAIN_SERVICE=='com.gtht.traderesearch.manager'
    assert manager.LEGACY_KEYCHAIN_SERVICE=='com.gtht.factortester.manager'


def test_manager_keychain_fallback_and_logout_preserve_service_boundaries(monkeypatch):
    from types import SimpleNamespace
    from tools.cli.manager import config as manager
    monkeypatch.setattr(manager.platform, 'system', lambda: 'Darwin')
    monkeypatch.setattr(manager, 'config_env', lambda name: None)
    calls = []
    responses = iter([SimpleNamespace(returncode=44, stdout=''),
                      SimpleNamespace(returncode=0, stdout='legacy-fixture\n')])
    def run(args, **kwargs):
        calls.append(args)
        return next(responses)
    monkeypatch.setattr(manager.subprocess, 'run', run)
    store = manager.ManagerCredentialStore(manager.ManagerConfig('https://manager.example:7998'))
    assert store.read() == 'legacy-fixture'
    assert [call[call.index('-s') + 1] for call in calls] == [manager.KEYCHAIN_SERVICE, manager.LEGACY_KEYCHAIN_SERVICE]
    calls.clear()
    responses = iter([SimpleNamespace(returncode=1, stdout='')])
    assert store.read() == ''
    assert len(calls) == 1
    calls.clear()
    monkeypatch.setattr(manager.subprocess, 'run', lambda args, **kwargs: calls.append(args))
    store.clear()
    assert [call[call.index('-s') + 1] for call in calls] == [manager.KEYCHAIN_SERVICE, manager.LEGACY_KEYCHAIN_SERVICE]


def test_manager_keychain_write_deletes_legacy_only_after_success(monkeypatch):
    import subprocess
    from tools.cli.manager import config as manager
    monkeypatch.setattr(manager.platform, 'system', lambda: 'Darwin')
    calls = []
    def failed(args, **kwargs):
        calls.append(args)
        raise subprocess.CalledProcessError(1, args)
    monkeypatch.setattr(manager.subprocess, 'run', failed)
    store = manager.ManagerCredentialStore(manager.ManagerConfig('https://manager.example:7998'))
    with pytest.raises(subprocess.CalledProcessError):
        store.write('fixture')
    assert len(calls) == 1
    calls.clear()
    monkeypatch.setattr(manager.subprocess, 'run', lambda args, **kwargs: calls.append(args))
    store.write('fixture')
    assert [call[call.index('-s') + 1] for call in calls] == [manager.KEYCHAIN_SERVICE, manager.LEGACY_KEYCHAIN_SERVICE]


@pytest.mark.parametrize('prefix', ['TRADERESEARCH_', 'FACTORTESTER_'])
def test_isolated_manager_store_never_reads_writes_or_clears_shared_keychain(monkeypatch, tmp_path, prefix):
    from tools.cli.manager import config as manager
    from tools.cli import native_session

    monkeypatch.setenv(prefix+'HOME', str(tmp_path/'home'))
    monkeypatch.setenv(prefix+'MANAGER_CONFIG', str(tmp_path/'manager.json'))
    monkeypatch.setattr(manager.platform, 'system', lambda: 'Darwin')
    monkeypatch.setattr(native_session, 'load_token', lambda endpoint: '')
    def unexpected_keychain(*args, **kwargs):
        raise AssertionError('isolated credentials touched the shared macOS Keychain')
    monkeypatch.setattr(manager.subprocess, 'run', unexpected_keychain)
    store = manager.ManagerCredentialStore(manager.ManagerConfig('https://manager.example:7998'))
    assert store.read() == ''
    store.write('isolated-fixture')
    assert store.read() == 'isolated-fixture'
    assert store._fallback_path().is_relative_to(tmp_path)
    assert store._fallback_path().stat().st_mode & 0o777 == 0o600
    store.clear()
    assert store.read() == '' and not store._fallback_path().exists()


def test_release_builder_bundles_strategy_contract_with_canonical_cli(monkeypatch, tmp_path):
    from scripts.release import assets

    repo = tmp_path / "repo"
    wheel = tmp_path / "traderesearch-0.1.2-py3-none-any.whl"
    builds = []

    def build(source, name, output, *, extra_package_sources):
        builds.append((source, name, output, extra_package_sources))
        return wheel

    monkeypatch.setattr(assets, "_build_wheel", build)
    monkeypatch.setattr(assets.subprocess, "run", lambda *args, **kwargs: None)

    assert assets.build_python_assets(repo, tmp_path) == [wheel]
    assert builds == [(
        repo / "tools" / "cli", "traderesearch", tmp_path,
        ((repo / "tools" / "strategy_contract", "../strategy_contract"),),
    )]


def test_only_trade_research_skill_paths_are_packaged():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2]
    assert not (root / 'skills/factortester-research-skill').exists()
    assert not (root / 'skills/cli-anything-factortester-manager').exists()
    catalog = (root / 'server/manager/skills/catalog.json').read_text()
    assert 'traderesearch-research-skill' in catalog
    assert (root / 'skills/cli-anything-traderesearch-manager/SKILL.md').is_file()
    assert 'factortester-research-skill' not in catalog
    assert 'cli-anything-factortester-manager' not in catalog
