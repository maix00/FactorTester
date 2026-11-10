"""Backtest module registration and strategy parsing.

Inheritance chain:
    tools.data.modules.registry.ModuleRegistry  ← shared module behavior
        GroupTestModuleRegistry                  ← group strategy parsing
        LongShortModuleRegistry                  ← long-short strategy parsing

Executable modules self-register; these registries only compose modules and
normalize strategy configuration. Settings schemas are owned by the settings
package and are not exposed through the execution registry.
"""

from __future__ import annotations

from typing import Any

from tools.data.modules.registry import ModuleRegistry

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

_ALL_MODULE_CLASSES: tuple[type[ExecutableModule], ...] = (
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


# ── GroupTestModuleRegistry ───────────────────────────────────────


class GroupTestModuleRegistry(ModuleRegistry):
    """Registry for group-test (membership) strategies.

    Parses group configs with membership_index, group_id, display_name.
    """

    _module_classes = _ALL_MODULE_CLASSES


    # ── Strategy parsing ───────────────────────────────────────

    def parse_strategy(self, config: dict[str, Any]) -> dict[str, Any]:
        """Normalize a group-test strategy config.

        Expected config keys:
          - membership_index: int
          - group_id: str
          - display_name: str (or group_name)
          - initial_capital: float
          - ...other settings
        """
        parsed: dict[str, Any] = dict(config)
        strategy_id = str(
            config.get("strategy_id") or config.get("group_id") or config.get("id") or ""
        ).strip()
        display_name = str(
            config.get("display_name") or config.get("group_name")
            or config.get("name") or strategy_id
        ).strip()
        parsed["strategy_id"] = strategy_id
        parsed["display_name"] = display_name
        parsed.setdefault("strategy_kind", "group")
        return parsed

    def parse_group_strategies(
        self,
        configs: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Parse a list of group strategy configs."""
        return [self.parse_strategy(c) for c in configs]

    # ── default module keys for group test ──────────────────────

    @property
    def default_module_keys(self) -> tuple[str, ...]:
        return (
            "transaction_cost",
            "slippage",
            "volume_capacity",
            "margin",
            "order_sizing",
            "cash_rescale",
        )

    # ── progress manifest (infrastructure + module phases) ─────

    _INFRA_PROGRESS_PHASES: tuple[dict[str, Any], ...] = (
        {"key": "init",                 "label": "初始化"},
        {"key": "factor_eval",          "label": "因子计算"},
        {"key": "signal_sequence",      "label": "因子信号序列"},
        {"key": "returns_eval",         "label": "收益率计算"},
        {"key": "membership",           "label": "分组隶属"},
        {"key": "flat_membership",      "label": "展开隶属"},
        {"key": "remap",                "label": "产品映射"},
        {"key": "trade_data",           "label": "交易数据", "sub_steps": {
            "start":          "开始加载",
            "load_returns":   "加载收益",
            "load_prices":    "加载价格",
            "merge_products": "合并品种",
            "settlement":     "处理结算",
            "spec_bundle":    "计算规格",
            "fill_returns":   "填充收益",
            "build_configs":  "构建配置",
            "ready":          "数据就绪",
        }},
        {"key": "simulate",             "label": "模拟中", "sub_steps": {
            "slicing":        "结果切片",
        }},
        {"key": "batch",                "label": "批次结果"},
        {"key": "serialize",            "label": "序列化"},
    )

    def build_progress_manifest(self) -> list[dict[str, Any]]:
        """Full progress manifest: infrastructure phases + module phases.

        Infrastructure phases come first (in declaration order), then
        module phases (deduplicated by key).
        """
        seen: dict[str, dict[str, Any]] = {}
        # Infrastructure phases first
        for phase in self._INFRA_PROGRESS_PHASES:
            key = str(phase["key"])
            entry: dict[str, Any] = {"key": key, "label": str(phase["label"])}
            sub = phase.get("sub_steps")
            if sub:
                entry["sub_steps"] = dict(sub)
            seen[key] = entry
        # Module phases (dedup, merge sub_steps)
        for key, cls in sorted(self._by_key.items(), key=lambda kv: getattr(kv[1], "order", 0)):
            for phase in getattr(cls, "progress_phases", ()):
                phase_key = str(phase.get("key", ""))
                if not phase_key:
                    continue
                if phase_key in seen:
                    existing_sub = seen[phase_key].get("sub_steps") or {}
                    new_sub = phase.get("sub_steps") or {}
                    if new_sub:
                        seen[phase_key]["sub_steps"] = {**existing_sub, **new_sub}
                else:
                    seen[phase_key] = {
                        "key": phase_key,
                        "label": str(phase.get("label", phase_key)),
                    }
                    sub = phase.get("sub_steps")
                    if sub:
                        seen[phase_key]["sub_steps"] = dict(sub)
        return list(seen.values())


# ── LongShortModuleRegistry ───────────────────────────────────────


class LongShortModuleRegistry(ModuleRegistry):
    """Registry for long-short strategies.

    Parses LS configs with long_indices, short_indices, and computes
    resolved settings from the source group(s).
    """

    _module_classes = _ALL_MODULE_CLASSES

    def parse_strategy(self, config: dict[str, Any]) -> dict[str, Any]:
        """Normalize a long-short strategy config.

        Expected config keys:
          - long_indices: list[int] (group owner indices for long legs)
          - short_indices: list[int] (group owner indices for short legs)
          - strategy_id: str (e.g. "long-short:1")
          - display_name: str (or "name")
          - ...other settings (inherited from source group)
        """
        parsed: dict[str, Any] = dict(config)
        strategy_id = str(
            config.get("strategy_id") or config.get("id") or ""
        ).strip()
        display_name = str(
            config.get("display_name") or config.get("name") or strategy_id
        ).strip()
        parsed["strategy_id"] = strategy_id
        parsed["display_name"] = display_name
        parsed.setdefault("strategy_kind", "long_short")
        return parsed

    def parse_ls_strategies(
        self,
        configs: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Parse a list of long-short strategy configs."""
        return [self.parse_strategy(c) for c in configs]

    # ── default module keys for long-short ──────────────────────

    @property
    def default_module_keys(self) -> tuple[str, ...]:
        return (
            "transaction_cost",
            "slippage",
            "volume_capacity",
            "margin",
            "order_sizing",
            "cash_rescale",
        )


# ── Group identity helpers (shared) ────────────────────────────────

def _group_display_name(raw_group: dict[str, Any]) -> str:
    """Extract the display name from a frontend group payload."""
    return str(
        raw_group.get("name")
        or f'group-{raw_group.get("groupIndex", "?")}'
    )


def _product_list_from_raw_group(raw_group: dict[str, Any]) -> list[str] | None:
    """Extract product_list from a frontend group payload's productMask or productList."""
    raw = raw_group.get("productMask")
    if raw is None:
        raw = raw_group.get("productList")
    if isinstance(raw, dict):
        selected = [str(name) for name, enabled in raw.items() if enabled]
        return selected or None
    if isinstance(raw, list):
        selected = [str(name) for name in raw if name]
        return selected or None
    return None
