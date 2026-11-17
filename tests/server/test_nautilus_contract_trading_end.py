from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

import pytest

from server.services.nautilus_bridge.replay.catalog_replay import ReplayInput
from tests.nautilus_catalog_fixture import real_settlement_catalog_input
from tests.nautilus_catalog_probe import run_small_catalog_replay


@pytest.mark.parametrize("transport", ["catalog", "shared"])
def test_expiring_treasury_catalog_replays_final_session_close_without_settlement(tmp_path, transport):
    from zoneinfo import ZoneInfo

    from server.services.nautilus_bridge.catalog import stage_contract_minute_catalog

    minute, _official, options, _price = real_settlement_catalog_input("T", "2403")
    zone = ZoneInfo("Asia/Shanghai")
    day = date(2024, 3, 8)
    start = int(datetime.combine(day, time(9, 30), zone).timestamp()) * 10**9
    close = int(datetime.combine(day, time(11, 30), zone).timestamp()) * 10**9
    end = int(datetime.combine(day, time(15, 15), zone).timestamp()) * 10**9
    target = tmp_path / "expiry-catalog"
    receipt = stage_contract_minute_catalog(
        minute, target, trading_end_ns=close,
        **{**options, "start_ns": start, "end_ns": end},
    )
    assert receipt.last_available_ns == receipt.trading_end_ns == close
    assert receipt.selected_count == 120
    assert not receipt.settlement_input
    assert len([entry for entry in receipt.catalog_files if entry["type_name"] == "InstrumentStatus"]) == 1
    result = run_small_catalog_replay(
        (ReplayInput(target, options["contract_uid"]),),
        tmp_path / "out", input_transport=transport,
    )
    assert result.input_bars == 120
    assert result.native_iterations == 121
    assert result.native_settlements == 0


def test_local_source_clips_each_contract_at_its_own_final_session(tmp_path, monkeypatch):
    import json
    from dataclasses import replace
    from types import SimpleNamespace
    from zoneinfo import ZoneInfo

    from scripts.data_dir import load_runtime_settings
    from sources.ContractLifecycle import lifecycle
    from sources.LocalCNFutures import nautilus_catalog
    from traderesearch_data.nautilus import CatalogLoadRequest

    metadata = Path(load_runtime_settings()["sqlite_db_path"]).expanduser()
    if not metadata.is_file():
        pytest.skip("read-only local contract lifecycle metadata unavailable")
    monkeypatch.setattr(lifecycle, "CACHE_DB_PATH", metadata)
    tapes, specs = {}, {}
    for product in ("T", "TL"):
        for month in ("2403", "2406"):
            source, _official, options, _price = real_settlement_catalog_input(product, month)
            uid = options["contract_uid"]
            tapes[uid] = source
            specs[uid] = replace(
                options["instrument_spec"],
                price_increment=Decimal("0.01") if product == "TL" else Decimal("0.005"),
                price_precision=2 if product == "TL" else 3,
            )
    monkeypatch.setattr(nautilus_catalog, "find_contract_product", lambda uid: SimpleNamespace(
        uid=uid, get_parent_product=lambda: None,
    ))
    monkeypatch.setattr(nautilus_catalog, "instrument_fields", lambda _: {
        "multiplier": 10000, "price_increment": 0.005,
    })
    monkeypatch.setattr(nautilus_catalog, "build_contract_spec", lambda uid, **_: specs[uid])
    monkeypatch.setattr(nautilus_catalog, "contract_data_path_for", lambda uid, _product: tapes[uid])

    day = date(2024, 3, 8)
    zone = ZoneInfo("Asia/Shanghai")
    opening = int(datetime.combine(day, time(9, 30), zone).timestamp()) * 10**9
    early = int(datetime.combine(day, time(11, 30), zone).timestamp()) * 10**9
    regular = int(datetime.combine(day, time(15, 15), zone).timestamp()) * 10**9
    request = CatalogLoadRequest(
        source_key="LocalCNFuturesContractMIN1", frequency="MIN1",
        bundle_id="Local", bundle_version="test", bundle_fingerprint="sha256:" + "a" * 64,
        member_id="LocalCNFuturesContractMIN1",
        related_members=("FieldHistory:market_rules:exchange",),
        staging_requests=(), start_utc="", end_utc="", target_root=tmp_path / "catalogs",
        max_input_bars=1000, start_ns=opening, end_ns=regular,
    )
    staged = nautilus_catalog._stage_contract_catalogs(request, tuple(tapes))
    for uid, info in staged.items():
        receipt = json.loads((Path(info["catalog_dir"]) / "factor_tester_catalog_receipt.json").read_text())
        expiring = uid.endswith("|2403")
        assert receipt["last_available_ns"] == (early if expiring else regular)
        assert receipt["selected_count"] == (120 if expiring else 255)
        assert receipt.get("trading_end_ns") == (early if expiring else None)

    # The afternoon callback comes from a still-open June contract. The March
    # contract has a cached morning quote, but Nautilus must reject the order.
    from nautilus_trader.backtest import BacktestEngine
    from nautilus_trader.config import BacktestEngineConfig
    from nautilus_trader.execution import MakerTakerFeeModel
    from nautilus_trader.model import (
        AccountType, BarType, Currency, Money, OmsType, OrderSide, Quantity, TraderId, Venue,
    )
    from nautilus_trader.trading import Strategy
    from server.services.nautilus_bridge.replay.catalog_replay import _load_input, replay_catalog_batches

    march, june = [
        _load_input(ReplayInput(Path(staged[uid]["catalog_dir"]), uid))
        for uid in ("CFFEX|F|T|2403", "CFFEX|F|T|2406")
    ]
    rejects = []

    class LateOrder(Strategy):
        def on_start(self):
            self.submitted = False
            self.subscribe_bars(BarType.from_str(june[2]["bar_type"]))

        def on_bar(self, bar):
            if bar.ts_init <= early or self.submitted:
                return
            self.submitted = True
            self.submit_order(self.order_factory.market(
                instrument_id=march[3].id, order_side=OrderSide.BUY, quantity=Quantity.from_int(1),
            ))

        def on_order_rejected(self, event):
            rejects.append(str(event.reason))

    engine = BacktestEngine(config=BacktestEngineConfig(
        trader_id=TraderId.from_str("FT-EXPIRY-001"), shutdown_on_error=True,
    ))
    try:
        engine.add_venue(
            venue=Venue("CFFEX"), oms_type=OmsType.NETTING, account_type=AccountType.MARGIN,
            base_currency=Currency.from_str("CNY"), starting_balances=[Money.from_str("1000000 CNY")],
            fee_model=MakerTakerFeeModel(maker_rate=Decimal(0), taker_rate=Decimal(0)),
        )
        for row in (march, june):
            engine.add_instrument(row[3])
        engine.add_strategy(LateOrder())
        observed = replay_catalog_batches(engine, [march, june], max_input_bars=400)
        assert observed["bars"] == 375
        assert observed["additional_events"] == 1
        reason, = rejects
        assert "closed" in reason.lower() and "T2403.CFFEX" in reason
        assert engine.generate_order_fills_report().empty
    finally:
        engine.dispose()
