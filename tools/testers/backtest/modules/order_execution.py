"""OrderExecutionModule — order scheduling and fill price resolution.

Constructed orders are scheduled here independently of the strategy that
produced them. This module also resolves their effective base fill price;
slippage, fees and ledger updates then consume `order.effective_price`.
"""

from __future__ import annotations

from typing import Any, ClassVar, cast

import pandas as pd

from tools.testers.backtest.engines.native.events import EventKind
from tools.testers.backtest.engines.native.flow import Flow, Phase
from tools.testers.backtest.modules.engine import (
    EngineModule,
    bar_price_visibility_timestamp,
)
from tools.testers.backtest.modules.market_data import (
    MarketDataModule,
    market_data_store_for,
    market_price_tables_for,
    resolved_bar_frequency_for_strategy,
)
from tools.testers.backtest.modules.order_flow import order_flow_store_for
from tools.testers.backtest.modules.time_index_lookup import TableRowLocator
from .base import ExecutableModule, FieldDefinition, FieldRef


class OrderExecutionModule(ExecutableModule):
    key: ClassVar[str] = "order_execution"
    label: ClassVar[str] = "订单执行"

    execution_price_basis: ClassVar[FieldRef[str]] = FieldRef("execution_price_basis")
    volume_execution_price_basis: ClassVar[FieldRef[str]] = FieldRef("volume_execution_price_basis")
    order_type: ClassVar[FieldRef[str]] = FieldRef("order_type")
    matching_model: ClassVar[FieldRef[str]] = FieldRef("matching_model")
    execution_prices: ClassVar[FieldRef[Any]] = FieldRef("execution_prices")
    execution_timing: ClassVar[FieldRef[str]] = FieldRef("execution_timing")
    execution_delay_bars: ClassVar[FieldRef[int]] = FieldRef("execution_delay_bars")
    dispatched_order_events: ClassVar[FieldRef[Any]] = FieldRef("dispatched_order_events")

    fields: ClassVar[dict[str, FieldDefinition]] = {
        "execution_price_basis": FieldDefinition(
            public=False, label="价格", default="open", editor="select", tab="order",
            options=(("open", "下一 bar 开盘价"),),
            chip_template="价格: {value}", tab_label="订单执行", tab_order=120,
        ),
        "volume_execution_price_basis": FieldDefinition(
            public=True, label="容量撮合价格", default="close", editor="select", tab="order",
            options=(("close", "执行 bar 收盘价"), ("vwap", "执行 bar VWAP"), ("twap", "执行 bar TWAP")),
            visible_if={"matching_model": ("auto", "bar_volume_limited")},
            chip_template="容量价格: {value}", tab_label="订单执行", tab_order=120,
            help_text="完整 execution-bar volume 只能在 bar 完成后使用；价格代理也在该时点确认。",
        ),
        "order_type": FieldDefinition(
            public=True, label="订单", default="market", editor="select", tab="order",
            options=(("market", "市价单"), ("limit", "限价单")),
            chip_template="订单: {value}", tab_label="订单执行", tab_order=120,
        ),
        "matching_model": FieldDefinition(
            public=True, label="撮合", default="auto", editor="select", tab="order",
            options=(
                ("auto", "按流动性模式自动"),
                ("next_bar_full_fill", "下一 bar 全额成交"),
                ("bar_volume_limited", "执行 bar 完成后按成交量限制"),
            ),
            chip_template="撮合: {value}", tab_label="订单执行", tab_order=120,
        ),
        "execution_prices": FieldDefinition(public=False, display_value_kind="execution_price_table"),
        "execution_timing": FieldDefinition(
            public=False, label="成交时机", default="next_bar", editor="select", tab="order",
            options=(("next_bar", "下一 bar 开盘成交"),), chip_template="成交时机: {value}",
            tab_label="订单执行", tab_order=120,
        ),
        "execution_delay_bars": FieldDefinition(
            public=False, label="延迟", default=1, editor="number", tab="order",
            visible_if={"execution_timing": ("next_bar",)}, chip_template="延迟: {value}bar",
            tab_label="订单执行", tab_order=120,
        ),
        "dispatched_order_events": FieldDefinition(
            public=False, display_value_kind="event_draft_table",
        ),
    }

    schedule_order_execution: ClassVar[Flow] = Flow(
        "schedule_order_execution",
        inputs=(
            FieldRef("orders", "OrderConstructModule"),
            execution_timing, execution_delay_bars,
            execution_price_basis, matching_model,
            EngineModule.engine_mode, EngineModule.bar_open_visibility_delay,
            MarketDataModule.required_frequency, MarketDataModule.price_tables,
        ),
        outputs=(dispatched_order_events,),
        phase=Phase.PER_EVENT,
        event_kind=EventKind.SIGNAL,
        order=40,
        description="登记订单执行事件",
        compute=lambda state, ctx: _schedule_order_execution(state, ctx),
    )

    resolve_execution_price: ClassVar[Flow] = Flow(
        "resolve_execution_price",
        inputs=(execution_price_basis, MarketDataModule.current_prices, MarketDataModule.current_order_constraints),
        outputs=(execution_prices,),
        phase=Phase.PER_EVENT,
        event_kind=EventKind.ORDER,
        order=5,
        description="解析订单成交价",
        event_payload_inputs=("order",),
        compute=lambda state, ctx: _resolve_execution_price(state, ctx),
    )

    flows: ClassVar[tuple[Flow, ...]] = (
        schedule_order_execution,
        resolve_execution_price,
    )


def _schedule_order_execution(state: Any, ctx: Any) -> None:
    from tools.testers.backtest.modules.order_lifecycle.dispatch import (
        schedule_order_execution,
    )

    schedule_order_execution(state, ctx)


def _normalise_price_basis(value: object) -> str:
    basis = str(value or "open").lower()
    if basis not in {"open", "close", "vwap", "twap"}:
        raise ValueError(f"unsupported execution price basis: {basis!r}")
    return basis


def _price_table(state: Any, basis: str) -> pd.DataFrame:
    tables = market_price_tables_for(state)
    if isinstance(tables, dict):
        table = tables.get(basis)
        if isinstance(table, pd.DataFrame) and not table.empty:
            return table
    raise KeyError(f"market data does not provide execution price basis {basis!r}")


def _execution_price_at(
    state: Any,
    order: Any,
    basis: str,
    *,
    table: pd.DataFrame | None = None,
    store: Any | None = None,
    locator_cache: dict[int, TableRowLocator] | None = None,
) -> float:
    timestamp = cast(pd.Timestamp, order.get("price_timestamp", order.timestamp))
    if table is None:
        table = _price_table(state, basis)
    _require_price_visible(state, order, basis, table, timestamp)
    # ``row_at`` parses the table's DataIndex on every call.  ORDER replay
    # performs this lookup once per order; rebuilding the full MIN1 index
    # there made the per-order cost grow with the replay window (O(events ×
    # rows)).  PRE_REPLAY/market-data lookups already maintain this locator;
    # reuse the same run-scoped cache and keep a fallback for hand-built tests.
    store = store if store is not None else market_data_store_for(state)
    table_key = id(table)
    locator = locator_cache.get(table_key) if locator_cache is not None else None
    if locator is not None:
        pass
    else:
        index_entry = store.table_event_index_cache.get(table_key)
        if index_entry is None or index_entry[0] is not table.index:
            locator = TableRowLocator.for_table(table)
            store.table_event_index_cache[table_key] = (table.index, locator)
        else:
            locator = index_entry[1]
        if locator_cache is not None:
            locator_cache[table_key] = locator
    value = locator.value_at(table, timestamp, order.instrument, asof=False)
    return float(cast(Any, value))


def _require_price_visible(
    state: Any,
    order: Any,
    basis: str,
    table: pd.DataFrame,
    price_timestamp: pd.Timestamp,
) -> None:
    if basis == "open":
        return
    index = market_data_store_for(state).execution_price_index(table, order.instrument)
    if index.is_monotonic_increasing and index.is_unique:
        price_pos = int(index.searchsorted(price_timestamp, side="left"))
        if price_pos >= len(index) or pd.Timestamp(index[price_pos]) != price_timestamp:
            price_pos = -1
    else:
        positions = index.get_indexer(pd.Index([price_timestamp]))
        price_pos = int(positions[0]) if len(positions) else -1
    if price_pos < 0:
        raise KeyError(
            f"execution price timestamp {price_timestamp} is absent for "
            f"{order.instrument}"
        )
    config = state.config_for(order.strategy)
    visible_at = bar_price_visibility_timestamp(
        index,
        price_pos=price_pos,
        basis=basis,
        config=config,
        bar_freq=resolved_bar_frequency_for_strategy(
            state, order.strategy,
        ),
    )
    order_timestamp = pd.Timestamp(order.timestamp)
    if order_timestamp < visible_at:
        raise ValueError(
            f"execution basis {basis!r} for {order.instrument} is not visible "
            f"until {visible_at}; order timestamp is {order_timestamp}"
        )


def _resolve_execution_price(state: Any, ctx: Any) -> None:
    resolved: dict[Any, dict[Any, float]] = {}
    constraints = ctx.get(MarketDataModule.current_order_constraints, {})
    store = order_flow_store_for(state)
    price_tables: dict[str, pd.DataFrame] = {}
    locator_cache: dict[int, TableRowLocator] = {}
    market_store = market_data_store_for(state)
    for strategy in ctx.active_strategies:
        config = state.config_for(strategy)
        prices: dict[Any, float] = {}
        for order in ctx.payloads_for(strategy):
            basis = _normalise_price_basis(order.get(
                "execution_price_basis",
                config.get(OrderExecutionModule.execution_price_basis, "open"),
            ))
            if basis != "open" and order.get("matching_model") != "bar_volume_limited":
                raise ValueError("next-bar full-fill execution requires next-bar open price")
            # Resolve against this immutable attempt's own market timestamp and
            # basis.  A batch-level current_prices view cannot represent mixed
            # OPEN and completed-bar capacity attempts without overwriting one
            # order's policy with another's.
            table = price_tables.get(basis)
            if table is None:
                table = _price_table(state, basis)
                price_tables[basis] = table
            price = _execution_price_at(
                state, order, basis, table=table, store=market_store,
                locator_cache=locator_cache,
            )
            order.set("execution_price_basis", basis)
            order.set("effective_price", float(price))
            reject_reason = _reject_reason_for_order(order, constraints)
            if reject_reason:
                order.set("reject_reason", reject_reason)
                store.record(
                    order,
                    step="execution_constraint",
                    label="订单交易约束拒绝",
                    timestamp=ctx.timestamp,
                    details={"reject_reason": reject_reason},
                )
            else:
                store.record(
                    order,
                    step="resolve_execution_price",
                    label="解析成交价",
                    timestamp=ctx.timestamp,
                    details={"basis": basis, "price": float(price)},
                )
            prices[order.instrument] = float(price)
        ctx.set_for(OrderExecutionModule.execution_prices, strategy, prices)
        resolved[strategy] = prices
    ctx.set(OrderExecutionModule.execution_prices, resolved)


def _reject_reason_for_order(order: Any, constraints: Any) -> str | None:
    if not isinstance(constraints, dict):
        return "缺少订单交易约束"
    constraint = constraints.get(order.instrument)
    if constraint is None:
        return "缺少订单交易约束"
    if not bool(getattr(constraint, "tradable", True)):
        return str(getattr(constraint, "reason", "") or "当前不可交易")
    if float(getattr(order, "quantity", 0.0) or 0.0) > 0 and not bool(getattr(constraint, "can_buy", True)):
        return str(getattr(constraint, "reason", "") or "买入方向不可成交")
    if float(getattr(order, "quantity", 0.0) or 0.0) < 0 and not bool(getattr(constraint, "can_sell", True)):
        return str(getattr(constraint, "reason", "") or "卖出方向不可成交")
    return None
