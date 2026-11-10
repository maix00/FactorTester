"""Explicit catalog of executable modules for the compatibility engine."""

from __future__ import annotations

from .base import ExecutableModule
from .engine import EngineModule
from .strategy_book import StrategyBookModule
from .cash_pool import CashPoolModule
from .run_window import RunWindowModule
from .fee import FeeModule
from .slippage import SlippageModule
from .volume_capacity import VolumeCapacityMode
from .margin import MarginModule
from .margin_budget import MarginBudgetModule
from .order_execution import OrderExecutionModule
from .custom_product import CustomProductModule
from .order_construct import OrderConstructModule
from .cash_rescale import LedgerCashConstraintModule
from .ledger_module import LedgerModule
from .trading_rule import TradingRuleModule
from .product_selection import ProductSelectionModule
from .term_structure import (
    DeliveryForceCloseModule,
    RolloverModule,
    TermStructureExpandModule,
)
from .market_data import MarketDataModule
from .bar_events import BarEventModule
from .minor_unit import MinorUnitModule
from .factor import FactorModule
from .factor_signal import FactorSignalModule
from .target import TargetStrategyModule
from .strategy_hooks import StrategyRuntime
from .group_membership import GroupMembershipModule
from .long_short import LongShortCompositionModule
from .term_carry import TermCarryStrategyModule
from .order_flow import OrderFlowModule
from .equity_curve import EquityCurveModule
from .risk_metrics import RiskMetricsModule


# ── All known ExecutableModule subclasses for backtest ───────────

BACKTEST_MODULE_CLASSES: tuple[type[ExecutableModule], ...] = (
    EngineModule,
    StrategyBookModule,
    CashPoolModule,
    RunWindowModule,
    LedgerModule,
    OrderConstructModule,
    TradingRuleModule,
    ProductSelectionModule,
    TermStructureExpandModule,
    DeliveryForceCloseModule,
    RolloverModule,
    MarketDataModule,
    BarEventModule,
    StrategyRuntime,
    MinorUnitModule,
    FactorModule,
    FactorSignalModule,
    TargetStrategyModule,
    GroupMembershipModule,
    LongShortCompositionModule,
    TermCarryStrategyModule,
    FeeModule,
    SlippageModule,
    VolumeCapacityMode,
    MarginModule,
    MarginBudgetModule,
    OrderExecutionModule,
    CustomProductModule,
    LedgerCashConstraintModule,
    OrderFlowModule,
    EquityCurveModule,
    RiskMetricsModule,
)
