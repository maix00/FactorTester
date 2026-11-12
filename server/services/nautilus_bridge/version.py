"""Version identities used by the Nautilus bridge contracts."""

# Keep this aligned with vendor/nautilus_trader/python/pyproject.toml. A focused
# contract test checks the pin so catalogs and RunSpecs cannot drift.
NAUTILUS_VERSION = "2.0.0rc8"

# Contract for the frozen adapter projection. This is versioned separately
# from the outer backtest execution contract and the Nautilus source build.
NAUTILUS_EXECUTION_CONTRACT_VERSION = 3
