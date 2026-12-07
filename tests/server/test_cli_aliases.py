import tomllib
from pathlib import Path


def test_traderesearch_cli_aliases_share_legacy_entrypoints():
    """Retired aliases stay removed; both current commands use shipped bootstrap."""
    config = tomllib.loads(Path("tools/cli/pyproject.toml").read_text())
    scripts = config["project"]["scripts"]
    from tools.cli import bootstrap
    assert config["project"]["name"] == "traderesearch"
    assert "factortester" not in scripts and "factortester-manager" not in scripts
    for command, entry in (("traderesearch", "main"), ("traderesearch-manager", "manager_main")):
        assert scripts[command] == f"traderesearch_cli_bootstrap:{entry}"
        assert callable(getattr(bootstrap, entry))
