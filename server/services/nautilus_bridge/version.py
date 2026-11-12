"""Version identities used by the Nautilus bridge contracts."""

# Keep this aligned with vendor/nautilus_trader/python/pyproject.toml. A focused
# contract test checks the pin so catalogs and RunSpecs cannot drift.
NAUTILUS_VERSION = "2.0.0rc8"

# The outer RunSpec contract and the inner adapter projection are independently
# versioned from each other and from the Nautilus source build.
NAUTILUS_BACKTEST_CONTRACT_VERSION = 4
NAUTILUS_BRIDGE_CONTRACT_VERSION = 3
