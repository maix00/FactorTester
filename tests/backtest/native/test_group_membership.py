from __future__ import annotations

import uuid

import pandas as pd
import pytest

from tools.products.Product import Product
from tools.testers.backtest.engines.native.state import BacktestRunState
from tools.testers.backtest.engines.native.config import StrategyConfig
from tools.testers.backtest.engines.native.scheduler import EventQueue, FlowContext
from tools.strategies.actor import Strategy
from tools.testers.backtest.modules.factor_signal import FactorSignalModule
from tools.testers.backtest.modules.factor import FactorModule
from tools.testers.backtest.modules.group_membership import (
    GroupMembershipModule, _group_quantile_membership, target_trace_for,
)
from tools.testers.backtest.modules.market_data import MarketDataModule
from tools.testers.backtest.modules.strategy_book import (
    StrategyBookPolicies,
    StrategyIntentPolicy,
    strategy_book_store_for,
)
from tools.testers.backtest.modules.target import TargetStrategyModule
from tools.testers.backtest.modules.strategy_policy_dispatch import (
    generate_strategy_intents as _generate_strategy_intents,
)


def _product() -> Product:
    return Product(name=f"P-{uuid.uuid4().hex}", point_value=1, currency="CNY")

def test_group_quantile_membership_selects_highest_bucket_first():
    """group_index=0 ("第1组") is the highest-factor-value bucket -- the
    highest factor value belongs in the first group."""
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    signal_value = {p: float(i) for i, p in enumerate(products)}  # ranked: p0 < p1 < p2 < p3
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, signal_value)

    _group_quantile_membership(account, ctx)
    weights = ctx.get_for(GroupMembershipModule.target_weights, s)
    assert set(weights) == {products[2], products[3]}
    assert weights[products[2]] == pytest.approx(0.5)
    assert sum(weights.values()) == pytest.approx(1.0)


def test_group_policy_uses_bound_ranking_factor_role():
    strategy = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    config = StrategyConfig(strategy=strategy, field_values={
        GroupMembershipModule.split_count: 2,
        GroupMembershipModule.group_index: 0,
    })
    account = BacktestRunState(strategy_configs={strategy: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({strategy}))
    ctx.set_for(FactorSignalModule.signal_value, strategy, {
        product: float(len(products) - index) for index, product in enumerate(products)
    })
    ctx.set_for(FactorModule.factor_role_values, strategy, {
        "ranking": {product: float(index) for index, product in enumerate(products)},
    })

    _group_quantile_membership(account, ctx)

    weights = ctx.get_for(GroupMembershipModule.target_weights, strategy)
    assert set(weights) == {products[2], products[3]}


def test_group_screen_builds_dynamic_eligibility_before_ranking():
    strategy = Strategy(alias="screen")
    products = [_product() for _ in range(3)]
    config = StrategyConfig(strategy=strategy, field_values={
        GroupMembershipModule.split_count: 1,
        GroupMembershipModule.group_index: 0,
        GroupMembershipModule.screen_rule: "gte",
        GroupMembershipModule.screen_lower: 0.5,
        FactorModule.factor_role_bindings: {"screen": object()},
    })
    account = BacktestRunState(strategy_configs={strategy: config})

    selected = []
    for screen_values in ({products[0]: 1, products[1]: 0, products[2]: 1},
                          {products[0]: 0, products[1]: 1, products[2]: 0}):
        ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({strategy}))
        ctx.set_for(FactorSignalModule.signal_value, strategy, {p: float(i) for i, p in enumerate(products)})
        ctx.set_for(FactorModule.factor_role_values, strategy, {"screen": screen_values})
        _group_quantile_membership(account, ctx)
        selected.append(set(ctx.get_for(GroupMembershipModule.target_weights, strategy)))

    assert selected == [{products[0], products[2]}, {products[1]}]


def test_group_sizing_factor_allocates_only_within_selected_members():
    strategy = Strategy(alias="sizing")
    products = [_product() for _ in range(3)]
    config = StrategyConfig(strategy=strategy, field_values={
        GroupMembershipModule.split_count: 1,
        GroupMembershipModule.group_index: 0,
        GroupMembershipModule.allocation_policy: "factor_sizing",
        GroupMembershipModule.sizing_transform: "proportional",
        FactorModule.factor_role_bindings: {"sizing": object()},
    })
    account = BacktestRunState(strategy_configs={strategy: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({strategy}))
    ctx.set_for(FactorSignalModule.signal_value, strategy, {product: 1.0 for product in products})
    ctx.set_for(FactorModule.factor_role_values, strategy, {
        "sizing": {products[0]: 1.0, products[1]: 3.0, products[2]: float("nan")},
    })

    _group_quantile_membership(account, ctx)

    assert ctx.get_for(GroupMembershipModule.target_weights, strategy) == pytest.approx({
        products[0]: 0.25,
        products[1]: 0.75,
    })


def test_group_rejects_bound_role_that_would_be_a_silent_noop():
    strategy = Strategy(alias="invalid")
    config = StrategyConfig(strategy=strategy, field_values={
        FactorModule.factor_role_bindings: {"screen": object()},
    })
    account = BacktestRunState(strategy_configs={strategy: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({strategy}))

    with pytest.raises(ValueError, match="screen_rule"):
        _group_quantile_membership(account, ctx)


def test_group_rejects_threshold_only_factor_role():
    strategy = Strategy(alias="invalid-role")
    config = StrategyConfig(strategy=strategy, field_values={
        FactorModule.factor_role_bindings: {"entry": object()},
    })
    account = BacktestRunState(strategy_configs={strategy: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({strategy}))

    with pytest.raises(ValueError, match="incompatible with group"):
        _group_quantile_membership(account, ctx)


def test_group_quantile_membership_reuses_ranking_across_strategies_sharing_signal_value(monkeypatch):
    """Strategies sharing a factor's precomputed schedule are dispatched in
    the same SIGNAL batch (same ctx.active_strategies) and see byte-identical
    filtered signal_value -- only their group_index/split_count differ. The
    O(n log n) rank-and-sort should happen once per distinct signal_value
    content, not once per strategy, even when split_count differs too."""
    import tools.testers.backtest.modules.group.selection as selection_module

    rank_calls = 0
    real_rank = selection_module.rank_cross_section

    def _counting_rank(*args, **kwargs):
        nonlocal rank_calls
        rank_calls += 1
        return real_rank(*args, **kwargs)

    monkeypatch.setattr(selection_module, "rank_cross_section", _counting_rank)

    products = [_product() for _ in range(4)]
    signal_value = {p: float(i) for i, p in enumerate(products)}
    strategies = [Strategy(alias=f"S{i}") for i in range(5)]
    configs = {
        strategies[0]: StrategyConfig(strategy=strategies[0], field_values={
            GroupMembershipModule.split_count: 5, GroupMembershipModule.group_index: 0,
        }),
        strategies[1]: StrategyConfig(strategy=strategies[1], field_values={
            GroupMembershipModule.split_count: 5, GroupMembershipModule.group_index: 1,
        }),
        strategies[2]: StrategyConfig(strategy=strategies[2], field_values={
            GroupMembershipModule.split_count: 5, GroupMembershipModule.group_index: 2,
        }),
        strategies[3]: StrategyConfig(strategy=strategies[3], field_values={
            GroupMembershipModule.split_count: 5, GroupMembershipModule.group_index: 3,
        }),
        # different split_count, same signal_value content -- must still
        # share the cached ranking, since the ranked order itself doesn't
        # depend on split_count.
        strategies[4]: StrategyConfig(strategy=strategies[4], field_values={
            GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
        }),
    }
    account = BacktestRunState(strategy_configs=configs)
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset(strategies))
    for strategy in strategies:
        ctx.set_for(FactorSignalModule.signal_value, strategy, dict(signal_value))

    _group_quantile_membership(account, ctx)

    assert rank_calls == 1
    # sanity: each strategy still gets its own correct bucket
    weights0 = ctx.get_for(GroupMembershipModule.target_weights, strategies[0])
    weights4 = ctx.get_for(GroupMembershipModule.target_weights, strategies[4])
    assert set(weights0) == {products[3]}  # split_count=5, group_index=0 -> top 1/5
    assert set(weights4) == {products[2], products[3]}  # split_count=2, group_index=0 -> top half


def test_group_quantile_membership_reuses_raw_bucket_for_derived_group_sharing_split_and_index(monkeypatch):
    """A derived group shares its parent's split_count/group_index exactly
    (product_mask_names' own field docstring: "parent bucket intersected
    with mask") -- the raw bucket slice (before masking) should be computed
    once per (signal content, split_count, group_index), not once per
    strategy, even though the two strategies differ in product_mask_names."""
    import tools.testers.backtest.modules.group.selection as selection_module

    split_calls = 0
    real_split = selection_module.select_rank_group

    def _counting_split(*args, **kwargs):
        nonlocal split_calls
        split_calls += 1
        return real_split(*args, **kwargs)

    monkeypatch.setattr(selection_module, "select_rank_group", _counting_split)

    products = [_product() for _ in range(4)]
    signal_value = {p: float(i) for i, p in enumerate(products)}
    parent = Strategy(alias="parent")
    derived = Strategy(alias="derived")
    configs = {
        parent: StrategyConfig(strategy=parent, field_values={
            GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
        }),
        derived: StrategyConfig(strategy=derived, field_values={
            GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
            # same bucket as parent (top half = {products[2], products[3]}),
            # masked down to just products[2]
            GroupMembershipModule.product_mask_names: (products[2].name,),
        }),
    }
    account = BacktestRunState(strategy_configs=configs)
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({parent, derived}))
    ctx.set_for(FactorSignalModule.signal_value, parent, dict(signal_value))
    ctx.set_for(FactorSignalModule.signal_value, derived, dict(signal_value))

    _group_quantile_membership(account, ctx)

    # One toolkit split for the shared raw bucket; applying the derived mask
    # must not split or rerank the cross-section again.
    assert split_calls == 1
    parent_weights = ctx.get_for(GroupMembershipModule.target_weights, parent)
    derived_weights = ctx.get_for(GroupMembershipModule.target_weights, derived)
    assert set(parent_weights) == {products[2], products[3]}
    assert set(derived_weights) == {products[2]}


def test_event_intent_resolves_per_strategy_policy_through_strategy_book():
    strategy = Strategy(alias="custom")
    account = BacktestRunState(strategy_configs={strategy: StrategyConfig(strategy=strategy)})
    calls = []

    class RecordingPolicy(StrategyIntentPolicy):
        def generate_strategy_intents(self, state, ctx, selected_strategies):
            calls.append(tuple(selected_strategies))

    strategy_book_store_for(account).policies = StrategyBookPolicies(
        strategy_intent_by_alias={"custom": RecordingPolicy()},
    )
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({strategy}))

    _generate_strategy_intents(account, ctx, expected_kind="group")

    assert calls == [(strategy,)]


def test_group_quantile_membership_ignores_products_without_current_price():
    s = Strategy(alias="S")
    tradable, removed = _product(), _product()
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set(MarketDataModule.current_prices, {tradable: 10.0})
    ctx.set_for(FactorSignalModule.signal_value, s, {removed: 1.0, tradable: 2.0})

    _group_quantile_membership(account, ctx)

    weights = ctx.get_for(GroupMembershipModule.target_weights, s)
    assert weights == {tradable: pytest.approx(1.0)}


def test_group_quantile_membership_uses_explicit_tradable_status():
    s = Strategy(alias="S")
    tradable, halted = _product(), _product()
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set(MarketDataModule.current_prices, {tradable: 10.0, halted: 10.0})
    ctx.set(MarketDataModule.current_tradable_status, {tradable: True, halted: False})
    ctx.set_for(FactorSignalModule.signal_value, s, {halted: 100.0, tradable: 1.0})

    _group_quantile_membership(account, ctx)

    weights = ctx.get_for(GroupMembershipModule.target_weights, s)
    assert weights == {tradable: pytest.approx(1.0)}


def test_group_quantile_membership_applies_product_mask_after_full_bucket_selection():
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    signal_value = {p: float(i) for i, p in enumerate(products)}
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2,
        GroupMembershipModule.group_index: 0,
        # highest bucket is {products[2], products[3]}; mask excludes products[3]
        GroupMembershipModule.product_mask_names: tuple(p.name for p in products[:3]),
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set(MarketDataModule.current_prices, {p: 10.0 for p in products})
    ctx.set_for(FactorSignalModule.signal_value, s, signal_value)

    _group_quantile_membership(account, ctx)

    weights = ctx.get_for(GroupMembershipModule.target_weights, s)
    assert weights == {products[2]: pytest.approx(1.0)}


def test_equal_margin_allocation_reads_the_per_strategy_historical_field_override():
    """_set_current_historical_fields (market_data.py) computes a per-strategy
    override via ctx.set_for(..., strategy, ...) for engine_mode="custom"
    strategies with custom margin fields -- _allocate_equal_margin must
    actually read that per-strategy value (ctx.get_for), not just the
    global one (ctx.get), or a strategy's custom margin ratios silently
    never take effect."""
    s = Strategy(alias="S")
    products = [_product() for _ in range(2)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.allocation_policy: "equal_margin",
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p: 1.0 for p in products})
    # global fields say both products have equal margin ratio (would give
    # equal weight); the per-strategy override says product[0] has a much
    # higher ratio (lower weight) -- only the per-strategy read should win.
    ctx.set(MarketDataModule.current_historical_fields, {
        products[0]: {"LongMarginRatioByMoney": 0.1},
        products[1]: {"LongMarginRatioByMoney": 0.1},
    })
    ctx.set_for(MarketDataModule.current_historical_fields, s, {
        products[0]: {"LongMarginRatioByMoney": 0.4},
        products[1]: {"LongMarginRatioByMoney": 0.1},
    })

    _group_quantile_membership(account, ctx)

    weights = ctx.get_for(GroupMembershipModule.target_weights, s)
    # equal_margin weights ∝ 1/ratio: product[0] gets 1/0.4=2.5, product[1] gets 1/0.1=10
    total = 2.5 + 10.0
    assert weights[products[0]] == pytest.approx(2.5 / total)
    assert weights[products[1]] == pytest.approx(10.0 / total)


def test_group_quantile_membership_selects_lowest_bucket_last():
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    signal_value = {p: float(i) for i, p in enumerate(products)}
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 1,
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, signal_value)

    _group_quantile_membership(account, ctx)
    weights = ctx.get_for(GroupMembershipModule.target_weights, s)
    assert set(weights) == {products[0], products[1]}


def test_buy_and_hold_freezes_target_weights_after_first_computation():
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.position_policy: "buy_and_hold",
    })
    account = BacktestRunState(strategy_configs={s: config})

    ctx1 = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx1.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx1)
    first_weights = ctx1.get_for(GroupMembershipModule.target_weights, s)
    assert set(first_weights) == {products[2], products[3]}

    # signal completely reverses ranking -- under rebalance_to_target this
    # would select the opposite bucket; buy_and_hold must ignore it
    ctx2 = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx2.set_for(FactorSignalModule.signal_value, s, {p: float(len(products) - i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx2)
    second_weights = ctx2.get_for(GroupMembershipModule.target_weights, s)
    assert second_weights == first_weights


def test_rebalance_to_target_recomputes_every_time():
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.position_policy: "rebalance_to_target",
    })
    account = BacktestRunState(strategy_configs={s: config})

    ctx1 = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx1.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx1)
    first_weights = ctx1.get_for(GroupMembershipModule.target_weights, s)

    ctx2 = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx2.set_for(FactorSignalModule.signal_value, s, {p: float(len(products) - i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx2)
    second_weights = ctx2.get_for(GroupMembershipModule.target_weights, s)
    assert second_weights != first_weights
    assert set(second_weights) == {products[0], products[1]}


def test_membership_change_trigger_skips_recompute_when_bucket_unchanged():
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.rebalance_trigger: "membership_change",
    })
    account = BacktestRunState(strategy_configs={s: config})

    ctx1 = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx1.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx1)
    first_weights = ctx1.get_for(GroupMembershipModule.target_weights, s)

    # signal values shift slightly but the bottom-2 bucket membership is identical
    ctx2 = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx2.set_for(FactorSignalModule.signal_value, s, {p: float(i) + 0.1 for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx2)
    second_weights = ctx2.get_for(GroupMembershipModule.target_weights, s)
    assert second_weights == first_weights


def test_membership_change_trigger_recomputes_when_bucket_actually_changes():
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.rebalance_trigger: "membership_change",
    })
    account = BacktestRunState(strategy_configs={s: config})

    ctx1 = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx1.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx1)
    first_weights = ctx1.get_for(GroupMembershipModule.target_weights, s)
    assert set(first_weights) == {products[2], products[3]}

    ctx2 = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx2.set_for(FactorSignalModule.signal_value, s, {p: float(len(products) - i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx2)
    second_weights = ctx2.get_for(GroupMembershipModule.target_weights, s)
    assert set(second_weights) == {products[0], products[1]}
    assert second_weights != first_weights


def test_scheduled_trigger_raises_not_implemented():
    s = Strategy(alias="S")
    products = [_product() for _ in range(2)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.rebalance_trigger: "scheduled",
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    with pytest.raises(NotImplementedError):
        _group_quantile_membership(account, ctx)


def test_membership_change_trigger_rejects_inverse_volatility_allocation():
    """membership_change's reuse-shortcut assumes weight is a pure function
    of membership size ("same set -> same weights"), true only for
    equal_notional. inverse_volatility derives weight from trailing
    volatility at ctx.timestamp -- a rolling window that drifts every bar
    even for a fixed membership set -- so reusing stale weights here would
    silently serve a no-longer-risk-balanced allocation. Must reject, not
    silently misbehave."""
    s = Strategy(alias="S")
    products = [_product() for _ in range(2)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.rebalance_trigger: "membership_change",
        GroupMembershipModule.allocation_policy: "inverse_volatility",
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    with pytest.raises(ValueError, match="membership_change"):
        _group_quantile_membership(account, ctx)


def test_membership_change_trigger_rejects_equal_margin_allocation():
    s = Strategy(alias="S")
    products = [_product() for _ in range(2)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.rebalance_trigger: "membership_change",
        GroupMembershipModule.allocation_policy: "equal_margin",
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    with pytest.raises(ValueError, match="membership_change"):
        _group_quantile_membership(account, ctx)


def test_membership_change_trigger_still_allowed_with_equal_notional_allocation():
    s = Strategy(alias="S")
    products = [_product() for _ in range(2)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.rebalance_trigger: "membership_change",
        GroupMembershipModule.allocation_policy: "equal_notional",
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})

    _group_quantile_membership(account, ctx)

    weights = ctx.get_for(GroupMembershipModule.target_weights, s)
    assert set(weights) == set(products)


def test_inverse_volatility_allocates_more_to_calmer_product():
    s = Strategy(alias="S")
    p_calm, p_volatile = _product(), _product()
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.allocation_policy: "inverse_volatility",
        GroupMembershipModule.volatility_lookback: 3,
    })
    account = BacktestRunState(strategy_configs={s: config})
    idx = pd.date_range("2024-01-01", periods=5)
    account.market_data_store.current_prices_table = pd.DataFrame({
        p_calm: [100.0, 101.0, 100.0, 101.0, 100.0],       # low volatility
        p_volatile: [100.0, 120.0, 90.0, 130.0, 80.0],      # high volatility
    }, index=idx)

    ctx = FlowContext(timestamp=idx[-1], event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p_calm: 1.0, p_volatile: 1.0})
    _group_quantile_membership(account, ctx)
    weights = ctx.get_for(GroupMembershipModule.target_weights, s)

    assert weights[p_calm] > weights[p_volatile]
    assert sum(weights.values()) == pytest.approx(1.0)


def test_inverse_volatility_reuses_rolling_volatility_table(monkeypatch):
    build_calls = 0
    real_pct_change = pd.DataFrame.pct_change

    def _counting_pct_change(self, *args, **kwargs):
        nonlocal build_calls
        build_calls += 1
        return real_pct_change(self, *args, **kwargs)

    monkeypatch.setattr(pd.DataFrame, "pct_change", _counting_pct_change)

    s = Strategy(alias="S")
    p_calm, p_volatile = _product(), _product()
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1,
        GroupMembershipModule.group_index: 0,
        GroupMembershipModule.allocation_policy: "inverse_volatility",
        GroupMembershipModule.volatility_lookback: 3,
    })
    account = BacktestRunState(strategy_configs={s: config})
    idx = pd.date_range("2024-01-01", periods=6)
    account.market_data_store.current_prices_table = pd.DataFrame({
        p_calm: [100.0, 101.0, 100.0, 101.0, 100.0, 101.0],
        p_volatile: [100.0, 120.0, 90.0, 130.0, 80.0, 140.0],
    }, index=idx)

    for timestamp in (idx[-2], idx[-1]):
        ctx = FlowContext(timestamp=timestamp, event_queue=EventQueue(), active_strategies=frozenset({s}))
        ctx.set_for(FactorSignalModule.signal_value, s, {p_calm: 1.0, p_volatile: 1.0})
        _group_quantile_membership(account, ctx)

    assert build_calls == 1
    assert len(account.target_store.rolling_volatility_tables) == 1
    assert len(account.target_store.rolling_volatility_locators) == 1


def test_inverse_volatility_warmup_equal_notional_fallback_for_insufficient_history():
    s = Strategy(alias="S")
    p_established, p_new = _product(), _product()
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.allocation_policy: "inverse_volatility",
        GroupMembershipModule.volatility_lookback: 3,
        GroupMembershipModule.volatility_warmup: "equal_notional",
    })
    account = BacktestRunState(strategy_configs={s: config})
    idx = pd.date_range("2024-01-01", periods=5)
    account.market_data_store.current_prices_table = pd.DataFrame({
        p_established: [100.0, 101.0, 100.0, 101.0, 100.0],
        p_new: [None, None, None, None, 100.0],  # just appeared, no trailing history
    }, index=idx)

    ctx = FlowContext(timestamp=idx[-1], event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p_established: 1.0, p_new: 1.0})
    _group_quantile_membership(account, ctx)
    weights = ctx.get_for(GroupMembershipModule.target_weights, s)

    assert weights[p_new] == pytest.approx(0.5)  # fell back to its equal-notional share
    assert sum(weights.values()) == pytest.approx(1.0)


def test_inverse_volatility_warmup_error_raises_for_insufficient_history():
    s = Strategy(alias="S")
    p_new = _product()
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 1, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.allocation_policy: "inverse_volatility",
        GroupMembershipModule.volatility_lookback: 10,
        GroupMembershipModule.volatility_warmup: "error",
    })
    account = BacktestRunState(strategy_configs={s: config})
    idx = pd.date_range("2024-01-01", periods=2)
    account.market_data_store.current_prices_table = pd.DataFrame({p_new: [100.0, 101.0]}, index=idx)

    ctx = FlowContext(timestamp=idx[-1], event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p_new: 1.0})
    with pytest.raises(ValueError):
        _group_quantile_membership(account, ctx)


def test_target_trace_records_fresh_computation():
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
    })
    account = BacktestRunState(strategy_configs={s: config})
    t = pd.Timestamp("2024-01-01")

    ctx = FlowContext(timestamp=t, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx)

    trace = target_trace_for(account, s)
    assert t.isoformat() in trace
    assert trace[t.isoformat()] == {str(products[2]): 0.5, str(products[3]): 0.5}


def test_target_trace_not_recorded_when_membership_change_skips_recompute():
    s = Strategy(alias="S")
    products = [_product() for _ in range(4)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
        GroupMembershipModule.rebalance_trigger: "membership_change",
    })
    account = BacktestRunState(strategy_configs={s: config})
    t1, t2 = pd.Timestamp("2024-01-01"), pd.Timestamp("2024-01-02")

    ctx1 = FlowContext(timestamp=t1, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx1.set_for(FactorSignalModule.signal_value, s, {p: float(i) for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx1)

    ctx2 = FlowContext(timestamp=t2, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx2.set_for(FactorSignalModule.signal_value, s, {p: float(i) + 0.1 for i, p in enumerate(products)})
    _group_quantile_membership(account, ctx2)

    trace = target_trace_for(account, s)
    assert t1.isoformat() in trace
    assert t2.isoformat() not in trace  # membership unchanged, no fresh trace entry


def test_nan_signal_values_are_excluded_from_every_bucket():
    """A product whose factor value is NaN on this cross-section cannot be
    ranked. Industry cross-section convention (Alphalens/Qlib quantile
    bucketing): NaN samples are dropped from the ranking entirely and the
    bucket boundaries are computed over the valid universe -- a NaN product
    silently landing in some bucket (wherever an undefined NaN comparison
    happens to leave it in the sort) is a correctness bug, not a tie."""
    s_top, s_bottom = Strategy(alias="TOP"), Strategy(alias="BOTTOM")
    products = [_product() for _ in range(4)]
    nan_product = _product()
    signal_value = {p: float(i) for i, p in enumerate(products)}  # p0 < p1 < p2 < p3
    signal_value[nan_product] = float("nan")

    config_top = StrategyConfig(strategy=s_top, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 0,
    })
    config_bottom = StrategyConfig(strategy=s_bottom, field_values={
        GroupMembershipModule.split_count: 2, GroupMembershipModule.group_index: 1,
    })
    account = BacktestRunState(strategy_configs={s_top: config_top, s_bottom: config_bottom})
    ctx = FlowContext(
        timestamp=None, event_queue=EventQueue(),
        active_strategies=frozenset({s_top, s_bottom}),
    )
    ctx.set_for(FactorSignalModule.signal_value, s_top, dict(signal_value))
    ctx.set_for(FactorSignalModule.signal_value, s_bottom, dict(signal_value))

    _group_quantile_membership(account, ctx)

    top = ctx.get_for(GroupMembershipModule.target_weights, s_top)
    bottom = ctx.get_for(GroupMembershipModule.target_weights, s_bottom)
    assert nan_product not in top and nan_product not in bottom
    # bucket boundaries over the 4 valid products: top half / bottom half
    assert set(top) == {products[2], products[3]}
    assert set(bottom) == {products[0], products[1]}
    assert sum(top.values()) == pytest.approx(1.0)
    assert sum(bottom.values()) == pytest.approx(1.0)


def test_all_nan_cross_section_produces_empty_target():
    """When every signal value is NaN at a timestamp (e.g. factor warmup not
    yet satisfied for any product), the rebalance target must be empty --
    not an arbitrary bucket of unrankable products."""
    s = Strategy(alias="S")
    products = [_product() for _ in range(3)]
    config = StrategyConfig(strategy=s, field_values={
        GroupMembershipModule.split_count: 3, GroupMembershipModule.group_index: 0,
    })
    account = BacktestRunState(strategy_configs={s: config})
    ctx = FlowContext(timestamp=None, event_queue=EventQueue(), active_strategies=frozenset({s}))
    ctx.set_for(FactorSignalModule.signal_value, s, {p: float("nan") for p in products})

    _group_quantile_membership(account, ctx)

    assert ctx.get_for(GroupMembershipModule.target_weights, s) == {}
