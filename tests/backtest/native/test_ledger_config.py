from __future__ import annotations

from tools.testers.backtest.engines.native.state import BacktestRunState
from tools.testers.backtest.engines.native.strategy_config_builder import (
    apply_strategy_configs,
    build_strategy_configs,
)
from tools.testers.backtest.modules.engine import EngineModule
from tools.testers.backtest.modules.fee import FeeModule
from tools.testers.backtest.modules.market_data import (
    _required_market_rule_field_names,
    _transaction_fee_source_for_state,
)
from tools.testers.backtest.modules.margin import MarginModule
from tools.testers.backtest.modules.strategy_book import StrategyBook
from tools.testers.backtest.modules.trading_rule import TradingRuleModule


_GROUP_FIELDS = {"split_count": 5, "group_index": 1}


def test_retired_profile_is_absent_while_explicit_fee_sources_remain() -> None:
    assert "counterparty_profile" not in EngineModule.fields
    fee_source = FeeModule.fields["transaction_fee_source"]
    fee_options = {value for value, _label in fee_source.options}

    assert {"exchange", "openctp"} <= fee_options
    assert "counterparty_profile" not in (fee_source.default_if or {})


def test_market_data_fee_source_is_selected_from_explicit_ledger_config() -> None:
    state = BacktestRunState()
    apply_strategy_configs(
        state,
        {"A1": {"engine_mode": "custom", **_GROUP_FIELDS}},
        ledger_configs={
            "private:A1": {
                "fee_mode": "auto",
                "transaction_fee_source": "openctp",
            },
        },
    )

    assert _transaction_fee_source_for_state(state) == "openctp"


def test_market_data_rejects_mixed_fee_sources_in_one_native_run() -> None:
    state = BacktestRunState()
    book = StrategyBook.from_dict({
        "strategies": {
            "A1": "book-a",
            "A2": "book-b",
        },
    })
    apply_strategy_configs(
        state,
        {
            "A1": {"engine_mode": "custom", **_GROUP_FIELDS},
            "A2": {"engine_mode": "custom", **_GROUP_FIELDS},
        },
        strategy_book=book,
        ledger_configs={
            "book-a": {"fee_mode": "auto", "transaction_fee_source": "exchange"},
            "book-b": {"fee_mode": "auto", "transaction_fee_source": "openctp"},
        },
    )

    try:
        _transaction_fee_source_for_state(state)
    except ValueError as exc:
        assert "只能使用一个交易费来源" in str(exc)
    else:
        raise AssertionError("expected mixed transaction fee sources to fail")


def test_explicit_margin_close_keeps_chip_value_and_skips_margin_flows() -> None:
    state = BacktestRunState()
    apply_strategy_configs(
        state,
        {"A1": {"engine_mode": "auto", "margin_mode": "none", **_GROUP_FIELDS}},
    )

    ledger_id = next(iter(state.ledger_configs))
    ledger_config = state.ledger_config_for(ledger_id)
    assert ledger_config.margin_mode == "none"
    assert ledger_config.cost_basis_method is None

    strategy_config = next(iter(state.strategy_configs.values()))
    assert not strategy_config.uses_flow("register_margin_check_notices")
    assert not strategy_config.uses_flow("apply_margin_requirement_change")
    assert not strategy_config.uses_flow("handle_margin_liquidation_notice")
    fields = set(_required_market_rule_field_names(state))
    assert not {
        "LongMarginRatioByMoney",
        "ShortMarginRatioByMoney",
        "LongMarginRatioByVolume",
        "ShortMarginRatioByVolume",
    } & fields


def test_build_strategy_configs_keeps_ledger_owned_fields_out_of_strategy_config() -> None:
    configs = build_strategy_configs({
        "A1": {
            "engine_mode": "custom",
            "fee_mode": "fixed",
            "margin_mode": "fixed",
            "accounting_mode": "Custom",
            **_GROUP_FIELDS,
        },
    })
    config = next(iter(configs.values()))

    assert config.get(FeeModule.fee_mode, None) is None
    assert config.get(MarginModule.margin_mode, None) is None
    assert config.get(TradingRuleModule.accounting_mode, None) is None


def test_engine_mode_basic_auto_exact_do_not_write_ledger_fields_to_strategy_config() -> None:
    configs = build_strategy_configs({
        "basic": {"engine_mode": "basic", **_GROUP_FIELDS},
        "auto": {"engine_mode": "auto", **_GROUP_FIELDS},
        "exact": {"engine_mode": "exact", **_GROUP_FIELDS},
    })

    assert {config.get(FeeModule.fee_mode, None) for config in configs.values()} == {None}


def test_apply_strategy_configs_projects_explicit_ledger_config_fields() -> None:
    state = BacktestRunState()
    book = StrategyBook.from_dict({
        "strategies": {
            "A1": "shared-book",
            "A2": "shared-book",
        },
    })
    apply_strategy_configs(
        state,
        {
            "A1": {"engine_mode": "custom", **_GROUP_FIELDS},
            "A2": {"engine_mode": "custom", **_GROUP_FIELDS},
        },
        strategy_book=book,
        ledger_configs={
            "shared-book": {
                "fee_mode": "fixed",
                "margin_mode": "fixed",
                "accounting_mode": "Custom",
                "daily_mark_to_market_enabled": True,
                "cost_basis_method": "FIFO",
            },
        },
    )

    ledger_config = state.ledger_config_for("shared-book")
    assert ledger_config.fee_mode == "fixed"
    assert ledger_config.margin_mode == "fixed"
    assert ledger_config.accounting_mode == "Custom"
    assert ledger_config.daily_mark_to_market_enabled is True
    assert ledger_config.cost_basis_method == "FIFO"
    assert {config.get(FeeModule.fee_mode, None) for config in state.strategy_configs.values()} == {None}


def test_apply_strategy_configs_rejects_conflicting_explicit_ledger_fields() -> None:
    state = BacktestRunState()
    book = StrategyBook.from_dict({
        "strategies": {
            "A1": {"ledger_ids": ["book-a", "book-b"], "default_ledger_id": "book-a"},
        },
    })

    try:
        apply_strategy_configs(
            state,
            {"A1": {"engine_mode": "custom", **_GROUP_FIELDS}},
            strategy_book=book,
            ledger_configs={
                "book-a": {"fee_mode": "fixed"},
                "book-b": {"fee_mode": "zero"},
            },
        )
    except ValueError as exc:
        assert "conflicting fee_mode" in str(exc)
    else:
        raise AssertionError("expected conflicting ledger config fields to fail")
