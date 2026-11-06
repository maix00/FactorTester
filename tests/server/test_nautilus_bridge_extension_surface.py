"""Contracts for the FactorTester-specific Nautilus Python composition."""

from __future__ import annotations

import importlib

from tests.nautilus_runtime import require_nautilus


def test_factor_tester_native_surface_includes_backtest_catalog_and_report_modules():
    require_nautilus()
    native = importlib.import_module("nautilus_trader._libnautilus")

    for name in (
        "analysis",
        "backtest",
        "common",
        "core",
        "data",
        "execution",
        "live",
        "model",
        "persistence",
        "portfolio",
        "risk",
        "serialization",
        "trading",
    ):
        assert hasattr(native, name), name

    from nautilus_trader.analysis import create_tearsheet
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.model import BarType, InstrumentId
    from nautilus_trader.persistence import ParquetDataCatalog

    assert callable(create_tearsheet)
    assert callable(getattr(BacktestEngine, "run_catalogs", None))
    assert BarType is not None
    assert InstrumentId is not None
    assert ParquetDataCatalog is not None
    assert callable(getattr(native, "attach_factor_family", None))
    assert callable(getattr(native, "replay_shared_inputs", None))
    assert getattr(native, "FACTOR_OBSERVED_SOURCE_ORDINAL_VERSION", None) == 1


def test_factor_tester_composition_does_not_register_exchange_adapters():
    require_nautilus()
    native = importlib.import_module("nautilus_trader._libnautilus")

    for name in (
        "architect_ax",
        "betfair",
        "binance",
        "blockchain",
        "bybit",
        "coinapi",
        "coinbase",
        "cryptography",
        "databento",
        "deribit",
        "derive",
        "dydx",
        "hyperliquid",
        "indicators",
        "infrastructure",
        "interactive_brokers",
        "kraken",
        "lighter",
        "network",
        "okx",
        "polymarket",
        "sandbox",
        "tardis",
        "testkit",
    ):
        assert not hasattr(native, name), name
