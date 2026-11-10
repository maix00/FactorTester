from __future__ import annotations

import uuid

import pandas as pd
import pytest

from tools.products.Product import Product
from tools.data.types.time_freq import DataFreq
from tools.testers.backtest.engines.native.events import EventKind
from tools.testers.backtest.engines.native.state import BacktestRunState
from tools.testers.backtest.engines.native.config import StrategyConfig
from tools.testers.backtest.engines.native.order import Order, OrderStatus
from tools.testers.backtest.engines.native.scheduler import EventQueue, FlowContext
from tools.strategies.actor import Strategy
from tools.testers.backtest.modules.engine import EngineModule
from tools.testers.backtest.modules.order_construct import OrderConstructModule
from tools.testers.backtest.modules.order_execution import OrderExecutionModule
from tools.testers.backtest.modules.order_lifecycle.dispatch import (
    resolve_execution_schedule as _resolve_execution_schedule,
    resolve_execution_timestamp as _resolve_execution_timestamp,
    schedule_order_execution as _schedule_order_execution,
)
from tools.testers.backtest.modules.order_lifecycle.execution_schedule import ExecutionScheduleContext
from tools.testers.backtest.modules.strategy_book import StrategyBookPolicies, strategy_book_store_for
from tools.testers.backtest.modules.volume_capacity import VolumeCapacityMode





def _product() -> Product:
    return Product(name=f"P-{uuid.uuid4().hex}", point_value=1, currency="CNY")


def test_execution_schedule_cache_reuses_next_bar_lookup():
    strategy = Strategy(alias="S")
    config = StrategyConfig(strategy=strategy, field_values={
        OrderExecutionModule.execution_delay_bars: 1,
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={strategy: config})
    idx = pd.date_range("2024-01-01 09:01", periods=3, freq="min", tz="Asia/Shanghai")
    account.market_data_store.current_prices_table = pd.DataFrame({"P": [1.0, 2.0, 3.0]}, index=idx)
    ctx = FlowContext(timestamp=idx[0], event_queue=EventQueue(), active_strategies=frozenset({strategy}))

    first = _resolve_execution_schedule(account, ctx, strategy)
    second = _resolve_execution_schedule(account, ctx, strategy)

    assert first == second
    assert first == (
        idx[0] + pd.Timedelta(microseconds=1),
        idx[1],
    )
    assert len(account.target_store.execution_schedule_cache) == 1


def test_execution_schedule_context_reuses_visibility_policy_for_product_legs(monkeypatch):
    strategy = Strategy(alias="visibility-cache")
    config = StrategyConfig(strategy=strategy, field_values={
        OrderExecutionModule.execution_delay_bars: 1,
        OrderExecutionModule.execution_price_basis: "open",
        EngineModule.bar_open_visibility_delay: "5ms",
    })
    account = BacktestRunState(strategy_configs={strategy: config})
    idx = pd.date_range("2024-01-01 09:01", periods=3, freq="min")
    table = pd.DataFrame({"P1": [1.0, 2.0, 3.0], "P2": [4.0, 5.0, 6.0]}, index=idx)
    account.market_data_store.current_prices_table = table
    ctx = FlowContext(timestamp=idx[0], event_queue=EventQueue(), active_strategies=frozenset({strategy}))
    schedule_context = ExecutionScheduleContext(
        config=config,
        timing="next_bar",
        model="next_bar_full_fill",
        basis="open",
        delay=1,
        bar_freq=DataFreq("MIN1"),
        table=table,
    )

    import tools.testers.backtest.modules.order_lifecycle.execution_schedule as schedule_module

    original = schedule_module.resolve_bar_visibility_policy
    calls = 0

    def counted_policy(value):
        nonlocal calls
        calls += 1
        return original(value)

    monkeypatch.setattr(schedule_module, "resolve_bar_visibility_policy", counted_policy)
    first = _resolve_execution_schedule(
        account, ctx, strategy, "P1", schedule_context=schedule_context,
    )
    second = _resolve_execution_schedule(
        account, ctx, strategy, "P2", schedule_context=schedule_context,
    )

    assert first == (idx[0] + pd.Timedelta(milliseconds=5), idx[1])
    assert second == (idx[0] + pd.Timedelta(milliseconds=5), idx[1])
    assert calls == 1


def test_resolve_execution_timestamp_rejects_same_bar_execution():
    s = Strategy(alias="S")
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "same_bar",
    })
    account = BacktestRunState(strategy_configs={s: config})
    t = pd.Timestamp("2024-01-01")
    ctx = FlowContext(timestamp=t, event_queue=EventQueue())
    with pytest.raises(ValueError, match="next-bar open"):
        _resolve_execution_timestamp(account, ctx, s)


def test_resolve_execution_timestamp_next_bar_advances_by_delay():
    s = Strategy(alias="S")
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_delay_bars: 2,
    })
    account = BacktestRunState(strategy_configs={s: config})
    account.market_data_store.current_prices_table = pd.DataFrame(
        {"P1": [1, 2, 3, 4]}, index=pd.date_range("2024-01-01", periods=4))
    t = pd.Timestamp("2024-01-01")
    ctx = FlowContext(timestamp=t, event_queue=EventQueue())
    result = _resolve_execution_timestamp(account, ctx, s)
    assert result == pd.Timestamp("2024-01-02") + pd.Timedelta(microseconds=1)


def test_resolve_execution_schedule_next_bar_open_uses_next_row_price_and_open_visibility_event():
    s_open = Strategy(alias="open")
    idx = pd.date_range("2024-01-01 09:01", periods=3, freq="1min")
    account = BacktestRunState(strategy_configs={
        s_open: StrategyConfig(strategy=s_open, field_values={
            OrderExecutionModule.execution_timing: "next_bar",
            OrderExecutionModule.execution_delay_bars: 1,
            OrderExecutionModule.execution_price_basis: "open",
        }),
    })
    account.market_data_store.current_prices_table = pd.DataFrame({"P1": [1, 2, 3]}, index=idx)
    ctx = FlowContext(timestamp=idx[0], event_queue=EventQueue())

    schedule = _resolve_execution_schedule(account, ctx, s_open)
    assert schedule is not None
    open_event_ts, open_price_ts = schedule

    assert open_event_ts == idx[0] + pd.Timedelta(microseconds=1)
    assert open_price_ts == idx[1]


def test_volume_limited_schedule_waits_until_target_bar_is_complete():
    strategy = Strategy(alias="volume-limited")
    idx = pd.date_range("2024-01-01 09:01", periods=3, freq="1min")
    account = BacktestRunState(strategy_configs={
        strategy: StrategyConfig(strategy=strategy, field_values={
            OrderExecutionModule.execution_timing: "next_bar",
            OrderExecutionModule.execution_delay_bars: 1,
            OrderExecutionModule.matching_model: "bar_volume_limited",
            OrderExecutionModule.volume_execution_price_basis: "close",
            VolumeCapacityMode.liquidity_mode: "volume_participation",
        }),
    })
    account.market_data_store.market_price_tables = {
        "close": pd.DataFrame({"P1": [1.0, 2.0, 3.0]}, index=idx),
    }
    ctx = FlowContext(timestamp=idx[0], event_queue=EventQueue())

    schedule = _resolve_execution_schedule(account, ctx, strategy)

    assert schedule == (idx[1], idx[1])


def test_resolve_execution_schedule_allows_configured_open_visibility_delay():
    s_open = Strategy(alias="open")
    idx = pd.date_range("2024-01-01 09:01", periods=3, freq="1min")
    account = BacktestRunState(strategy_configs={
        s_open: StrategyConfig(strategy=s_open, field_values={
            OrderExecutionModule.execution_timing: "next_bar",
            OrderExecutionModule.execution_delay_bars: 1,
            OrderExecutionModule.execution_price_basis: "open",
            EngineModule.bar_open_visibility_delay: "5ms",
        }),
    })
    account.market_data_store.current_prices_table = pd.DataFrame({"P1": [1, 2, 3]}, index=idx)
    ctx = FlowContext(timestamp=idx[0], event_queue=EventQueue())

    schedule = _resolve_execution_schedule(account, ctx, s_open)
    assert schedule is not None
    event_ts, price_ts = schedule

    assert event_ts == idx[0] + pd.Timedelta(milliseconds=5)
    assert price_ts == idx[1]


def test_resolve_execution_schedule_next_bar_open_does_not_leak_across_session_gap():
    s_open = Strategy(alias="open")
    idx = pd.DatetimeIndex([
        pd.Timestamp("2026-01-06 14:59", tz="Asia/Shanghai"),
        pd.Timestamp("2026-01-06 15:00", tz="Asia/Shanghai"),
        pd.Timestamp("2026-01-07 09:01", tz="Asia/Shanghai"),
    ])
    account = BacktestRunState(strategy_configs={
        s_open: StrategyConfig(strategy=s_open, field_values={
            OrderExecutionModule.execution_timing: "next_bar",
            OrderExecutionModule.execution_delay_bars: 1,
            OrderExecutionModule.execution_price_basis: "open",
            EngineModule.bar_open_visibility_delay: "1us",
        }),
    })
    account.market_data_store.current_prices_table = pd.DataFrame({"P1": [1, 2, 3]}, index=idx)
    ctx = FlowContext(timestamp=idx[1], event_queue=EventQueue())

    schedule = _resolve_execution_schedule(account, ctx, s_open)
    assert schedule is not None
    event_ts, price_ts = schedule

    assert event_ts == pd.Timestamp("2026-01-07 09:00:00.000001", tz="Asia/Shanghai")
    assert price_ts == idx[2]


def test_resolve_execution_schedule_uses_resolved_market_data_frequency():
    s_open = Strategy(alias="open")
    idx = pd.DatetimeIndex([
        pd.Timestamp("2026-01-06 15:00", tz="Asia/Shanghai"),
        pd.Timestamp("2026-01-07 09:31", tz="Asia/Shanghai"),
    ])
    account = BacktestRunState(strategy_configs={
        s_open: StrategyConfig(strategy=s_open, field_values={
            OrderExecutionModule.execution_timing: "next_bar",
            OrderExecutionModule.execution_delay_bars: 1,
            OrderExecutionModule.execution_price_basis: "open",
            EngineModule.bar_open_visibility_delay: "1us",
        }),
    })
    account.market_data_store.required_frequency_by_strategy[s_open] = DataFreq("MIN30")
    account.market_data_store.current_prices_table = pd.DataFrame({"P1": [1, 2]}, index=idx)
    ctx = FlowContext(timestamp=idx[0], event_queue=EventQueue())

    schedule = _resolve_execution_schedule(account, ctx, s_open)
    assert schedule is not None
    event_ts, price_ts = schedule

    assert event_ts == pd.Timestamp("2026-01-07 09:01:00.000001", tz="Asia/Shanghai")
    assert price_ts == idx[1]


def test_resolve_execution_schedule_rejects_non_positive_open_visibility_delay():
    s_open = Strategy(alias="open")
    idx = pd.date_range("2024-01-01 09:01", periods=3, freq="1min")
    account = BacktestRunState(strategy_configs={
        s_open: StrategyConfig(strategy=s_open, field_values={
            OrderExecutionModule.execution_timing: "next_bar",
            OrderExecutionModule.execution_delay_bars: 1,
            OrderExecutionModule.execution_price_basis: "open",
            EngineModule.bar_open_visibility_delay: "0ns",
        }),
    })
    account.market_data_store.current_prices_table = pd.DataFrame({"P1": [1, 2, 3]}, index=idx)
    ctx = FlowContext(timestamp=idx[0], event_queue=EventQueue())

    with pytest.raises(ValueError, match="bar_open_visibility_delay must be positive"):
        _resolve_execution_schedule(account, ctx, s_open)


def test_resolve_execution_schedule_rejects_non_open_price_basis():
    s = Strategy(alias="S")
    idx = pd.date_range("2024-01-01 09:01", periods=2, freq="1min")
    account = BacktestRunState(strategy_configs={
        s: StrategyConfig(strategy=s, field_values={
            OrderExecutionModule.execution_timing: "next_bar",
            OrderExecutionModule.execution_price_basis: "close",
        }),
    })
    account.market_data_store.current_prices_table = pd.DataFrame({"P1": [1, 2]}, index=idx)
    ctx = FlowContext(timestamp=idx[0], event_queue=EventQueue())

    with pytest.raises(ValueError, match="next-bar open"):
        _resolve_execution_schedule(account, ctx, s)


def test_resolve_execution_schedule_returns_none_without_future_bar():
    s = Strategy(alias="S")
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_delay_bars: 10,
    })
    account = BacktestRunState(strategy_configs={s: config})
    account.market_data_store.current_prices_table = pd.DataFrame(
        {"P1": [1, 2]}, index=pd.date_range("2024-01-01", periods=2))
    t = pd.Timestamp("2024-01-01")
    ctx = FlowContext(timestamp=t, event_queue=EventQueue())
    assert _resolve_execution_schedule(account, ctx, s) is None


def test_resolve_execution_schedule_returns_none_when_signal_is_after_price_index():
    s = Strategy(alias="S")
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_delay_bars: 1,
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={s: config})
    index = pd.date_range("2024-01-01 09:01", periods=2, freq="1min")
    account.market_data_store.current_prices_table = pd.DataFrame({"P1": [1, 2]}, index=index)
    ctx = FlowContext(timestamp=pd.Timestamp("2024-01-01 09:05"), event_queue=EventQueue())

    assert _resolve_execution_schedule(account, ctx, s) is None


def test_schedule_order_execution_skips_orders_without_future_bar():
    s = Strategy(alias="S")
    p = _product()
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={s: config})
    last = pd.Timestamp("2024-01-02")
    account.market_data_store.current_prices_table = pd.DataFrame(
        {p: [1, 2]}, index=pd.date_range("2024-01-01", periods=2))
    queue = EventQueue()
    order = Order(instrument=p, timestamp=last, quantity=10.0, intent_quantity=10.0, strategy=s)
    ctx = FlowContext(timestamp=last, event_queue=queue, active_strategies=frozenset({s}))
    ctx.set_for(OrderConstructModule.orders, s, [order])

    _schedule_order_execution(account, ctx)

    assert order.status == OrderStatus.DRAFT
    seen = []
    queue.set_dispatcher(EventKind.ORDER, lambda batch: seen.extend(batch))
    queue.run_until_drained()
    assert seen == []


def test_schedule_order_execution_accepts_and_pushes_event():
    s = Strategy(alias="S")
    p = _product()
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={s: config})
    account.market_data_store.current_prices_table = pd.DataFrame(
        {p: [1, 2]}, index=pd.date_range("2024-01-01", periods=2))
    queue = EventQueue()
    t = pd.Timestamp("2024-01-01")
    order = Order(instrument=p, timestamp=t, quantity=10.0, intent_quantity=10.0, strategy=s)
    ctx = FlowContext(timestamp=t, event_queue=queue, active_strategies=frozenset({s}))
    ctx.set_for(OrderConstructModule.orders, s, [order])

    _schedule_order_execution(account, ctx)

    assert order.status == OrderStatus.ACCEPTED
    seen = []
    queue.set_dispatcher(EventKind.ORDER, lambda batch: seen.extend(batch))
    queue.run_until_drained()
    assert len(seen) == 1
    assert seen[0].payload.order is order
    assert seen[0].payload.order_id == order.order_id
    assert seen[0].payload.revision == order.revision


def test_runtime_receives_submitted_and_accepted_on_separate_event_axis():
    s = Strategy(alias="status-events")
    p = _product()
    config = StrategyConfig(
        strategy=s,
        active_flow_names=frozenset({"strategy_runtime_on_order_status_event"}),
        field_values={
            OrderExecutionModule.execution_timing: "next_bar",
            OrderExecutionModule.execution_price_basis: "open",
        },
    )
    account = BacktestRunState(strategy_configs={s: config})
    account.market_data_store.current_prices_table = pd.DataFrame(
        {p: [1, 2]}, index=pd.date_range("2024-01-01", periods=2)
    )
    queue = EventQueue()
    timestamp = pd.Timestamp("2024-01-01")
    order = Order(
        instrument=p, timestamp=timestamp, quantity=10.0,
        intent_quantity=10.0, strategy=s,
    )
    ctx = FlowContext(
        timestamp=timestamp, event_queue=queue,
        active_strategies=frozenset({s}),
    )
    ctx.set_for(OrderConstructModule.orders, s, [order])

    _schedule_order_execution(account, ctx)

    status_events = []
    queue.set_dispatcher(EventKind.ORDER_STATUS, lambda batch: status_events.extend(batch))
    queue.run_until_drained()
    assert [event.payload.status for event in status_events] == [
        OrderStatus.SUBMITTED,
        OrderStatus.ACCEPTED,
    ]


def test_schedule_order_execution_uses_each_products_next_available_open_bar():
    s = Strategy(alias="S")
    day_product, night_product = _product(), _product()
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={s: config})
    index = pd.DatetimeIndex([
        pd.Timestamp("2026-01-05 15:00"),
        pd.Timestamp("2026-01-05 21:00"),
        pd.Timestamp("2026-01-06 09:01"),
    ])
    account.market_data_store.current_prices_table = pd.DataFrame(
        {
            day_product: [10.0, 10.0, 11.0],
            night_product: [20.0, 21.0, 22.0],
        },
        index=index,
    )
    account.market_data_store.market_price_tables = {
        "open": pd.DataFrame(
            {
                day_product: [10.0, float("nan"), 11.0],
                night_product: [20.0, 21.0, 22.0],
            },
            index=index,
        )
    }
    queue = EventQueue()
    t = pd.Timestamp("2026-01-05 15:00")
    day_order = Order(instrument=day_product, timestamp=t, quantity=1.0, intent_quantity=1.0, strategy=s)
    night_order = Order(instrument=night_product, timestamp=t, quantity=1.0, intent_quantity=1.0, strategy=s)
    ctx = FlowContext(timestamp=t, event_queue=queue, active_strategies=frozenset({s}))
    ctx.set_for(OrderConstructModule.orders, s, [day_order, night_order])

    _schedule_order_execution(account, ctx)

    assert night_order.get("price_timestamp") == pd.Timestamp("2026-01-05 21:00")
    assert day_order.get("price_timestamp") == pd.Timestamp("2026-01-06 09:01")


def test_schedule_order_execution_reuses_prepared_product_price_index(monkeypatch):
    strategy = Strategy(alias="prepared-index")
    product = _product()
    config = StrategyConfig(strategy=strategy, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={strategy: config})
    timestamps = pd.date_range("2026-01-05 09:00", periods=3, freq="1min")
    open_prices = pd.DataFrame({product: [10.0, float("nan"), 11.0]}, index=timestamps)
    account.market_data_store.publish_raw({
        "raw_prices": open_prices,
        "price_tables": {"open": open_prices},
    })
    order = Order(
        instrument=product,
        timestamp=timestamps[0],
        quantity=1.0,
        intent_quantity=1.0,
        strategy=strategy,
    )
    ctx = FlowContext(
        timestamp=timestamps[0],
        event_queue=EventQueue(),
        active_strategies=frozenset({strategy}),
    )
    ctx.set_for(OrderConstructModule.orders, strategy, [order])
    monkeypatch.setattr(
        pd.Series,
        "dropna",
        lambda *_args, **_kwargs: pytest.fail(
            "execution scheduling must use the PRE_REPLAY product index"
        ),
    )

    _schedule_order_execution(account, ctx)

    assert order.get("price_timestamp") == timestamps[2]


def test_schedule_order_execution_cancels_pending_order_still_genuinely_in_the_future():
    """A signal at t1 schedules an order for a later t3 (next_bar, delay
    spans two periods). Before t3 arrives, a fresh signal at t2 (t1 < t2 <
    t3) recomputes and supersedes it -- the old order is still strictly in
    the future relative to t2, so it gets cancelled."""
    s = Strategy(alias="S")
    p = _product()
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_delay_bars: 2,
    })
    account = BacktestRunState(strategy_configs={s: config})
    account.market_data_store.current_prices_table = pd.DataFrame(
        {p: [1, 2, 3, 4]}, index=pd.date_range("2024-01-01", periods=4))
    queue = EventQueue()
    t1, t2 = pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-02")

    old_order = Order(instrument=p, timestamp=t1, quantity=10.0, intent_quantity=10.0, strategy=s)
    ctx1 = FlowContext(timestamp=t1, event_queue=queue, active_strategies=frozenset({s}))
    ctx1.set_for(OrderConstructModule.orders, s, [old_order])
    _schedule_order_execution(account, ctx1)
    assert old_order.status == OrderStatus.ACCEPTED
    assert old_order.timestamp == pd.Timestamp("2024-01-02") + pd.Timedelta(microseconds=1)
    assert old_order.get("price_timestamp") == pd.Timestamp("2024-01-03")

    new_order = Order(instrument=p, timestamp=t2, quantity=20.0, intent_quantity=20.0, strategy=s)
    ctx2 = FlowContext(timestamp=t2, event_queue=queue, active_strategies=frozenset({s}))
    ctx2.set_for(OrderConstructModule.orders, s, [new_order])
    _schedule_order_execution(account, ctx2)

    assert old_order.status == OrderStatus.CANCELLED
    assert new_order.status == OrderStatus.ACCEPTED


def test_schedule_order_execution_replaces_pending_next_bar_open_order_at_same_signal_time():
    """With fixed next-bar-open execution, a pending order created at this
    signal timestamp still targets a future price row, so a recomputed order
    for the same strategy/product supersedes it."""
    s = Strategy(alias="S")
    p = _product()
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_delay_bars: 1,
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={s: config})
    account.market_data_store.current_prices_table = pd.DataFrame(
        {p: [1, 2]}, index=pd.date_range("2024-01-01", periods=2))
    queue = EventQueue()
    t = pd.Timestamp("2024-01-01")

    old_order = Order(instrument=p, timestamp=t, quantity=10.0, intent_quantity=10.0, strategy=s)
    ctx1 = FlowContext(timestamp=t, event_queue=queue, active_strategies=frozenset({s}))
    ctx1.set_for(OrderConstructModule.orders, s, [old_order])
    _schedule_order_execution(account, ctx1)
    assert old_order.status == OrderStatus.ACCEPTED

    new_order = Order(instrument=p, timestamp=t, quantity=20.0, intent_quantity=20.0, strategy=s)
    ctx2 = FlowContext(timestamp=t, event_queue=queue, active_strategies=frozenset({s}))
    ctx2.set_for(OrderConstructModule.orders, s, [new_order])
    _schedule_order_execution(account, ctx2)

    assert old_order.status == OrderStatus.CANCELLED
    assert new_order.status == OrderStatus.ACCEPTED


def test_schedule_order_execution_respects_strategy_book_pending_order_policy():
    s = Strategy(alias="S")
    p = _product()
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_delay_bars: 1,
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={s: config})
    account.market_data_store.current_prices_table = pd.DataFrame(
        {p: [1, 2]}, index=pd.date_range("2024-01-01", periods=2))
    strategy_book_store_for(account).policies = StrategyBookPolicies(
        pending_order_conflict=lambda _state, _strategy, _order, _timestamp: None
    )
    queue = EventQueue()
    t = pd.Timestamp("2024-01-01")

    old_order = Order(instrument=p, timestamp=t, quantity=10.0, intent_quantity=10.0, strategy=s)
    ctx1 = FlowContext(timestamp=t, event_queue=queue, active_strategies=frozenset({s}))
    ctx1.set_for(OrderConstructModule.orders, s, [old_order])
    _schedule_order_execution(account, ctx1)

    new_order = Order(instrument=p, timestamp=t, quantity=20.0, intent_quantity=20.0, strategy=s)
    ctx2 = FlowContext(timestamp=t, event_queue=queue, active_strategies=frozenset({s}))
    ctx2.set_for(OrderConstructModule.orders, s, [new_order])
    _schedule_order_execution(account, ctx2)

    assert old_order.status == OrderStatus.ACCEPTED
    assert new_order.status == OrderStatus.ACCEPTED


def test_schedule_order_execution_does_not_cancel_across_different_products():
    s = Strategy(alias="S")
    p1, p2 = _product(), _product()
    config = StrategyConfig(strategy=s, field_values={
        OrderExecutionModule.execution_timing: "next_bar",
        OrderExecutionModule.execution_price_basis: "open",
    })
    account = BacktestRunState(strategy_configs={s: config})
    account.market_data_store.current_prices_table = pd.DataFrame(
        {p1: [1, 2], p2: [1, 2]}, index=pd.date_range("2024-01-01", periods=2))
    queue = EventQueue()
    t = pd.Timestamp("2024-01-01")

    order1 = Order(instrument=p1, timestamp=t, quantity=10.0, intent_quantity=10.0, strategy=s)
    ctx1 = FlowContext(timestamp=t, event_queue=queue, active_strategies=frozenset({s}))
    ctx1.set_for(OrderConstructModule.orders, s, [order1])
    _schedule_order_execution(account, ctx1)

    order2 = Order(instrument=p2, timestamp=t, quantity=20.0, intent_quantity=20.0, strategy=s)
    ctx2 = FlowContext(timestamp=t, event_queue=queue, active_strategies=frozenset({s}))
    ctx2.set_for(OrderConstructModule.orders, s, [order2])
    _schedule_order_execution(account, ctx2)

    assert order1.status == OrderStatus.ACCEPTED  # untouched, different product
    assert order2.status == OrderStatus.ACCEPTED
