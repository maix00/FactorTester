"""Python freezes configurations; the composed Rust runtime owns decisions."""
import pytest
from dataclasses import asdict
from server.services.nautilus_bridge.strategy_families import CrossSectionalGroup, ThresholdState


def test_group_configuration_is_frozen_without_python_decision_path():
    group = CrossSectionalGroup(5, 2)
    assert asdict(group) == {
        "split_count": 5,
        "group_index": 2,
        "screen_rule": "disabled",
        "screen_lower": 0.0,
        "screen_upper": 0.0,
        "position_policy": "rebalance_to_target",
        "rebalance_trigger": "on_factor_signal",
        "allocation_policy": "equal_notional",
        "sizing_transform": "proportional",
        "volatility_lookback": 20,
        "volatility_warmup": "equal_notional",
        "quantity_rounding_policy": "floor_to_lot",
    }
    assert not hasattr(group, "members")
    with pytest.raises(ValueError): CrossSectionalGroup(5, 6)


@pytest.mark.parametrize("field,value", [
    ("position_policy", "unknown"),
    ("rebalance_trigger", "scheduled"),
])
def test_group_configuration_rejects_unmapped_policy_names(field, value):
    values = {"split_count": 2, "group_index": 1, field: value}
    with pytest.raises(ValueError):
        CrossSectionalGroup(**values)


@pytest.mark.parametrize("field,value", [
    ("split_count", 2.5),
    ("group_index", 1.5),
    ("volatility_lookback", 2.5),
    ("volatility_lookback", True),
])
def test_group_configuration_rejects_fractional_integer_parameters(field, value):
    values = {"split_count": 2, "group_index": 1, field: value}
    with pytest.raises(ValueError, match="integer"):
        CrossSectionalGroup(**values)


def test_family_runspec_integer_freezing_never_truncates_fractional_values():
    from server.services.nautilus_bridge.replay.family_policy import _family_integer

    assert _family_integer("32", "volatility_lookback", default=20) == 32
    with pytest.raises(ValueError, match="integer"):
        _family_integer(2.5, "volatility_lookback", default=20)


@pytest.mark.parametrize("policy", [
    "equal_notional", "inverse_volatility", "equal_margin", "factor_sizing",
])
def test_group_configuration_preserves_native_allocation_policies(policy):
    group = CrossSectionalGroup(2, 1, allocation_policy=policy)
    assert group.allocation_policy == policy


def test_group_configuration_rejects_membership_change_with_dynamic_allocation():
    with pytest.raises(ValueError, match="membership_change"):
        CrossSectionalGroup(
            2, 1, rebalance_trigger="membership_change",
            allocation_policy="inverse_volatility",
        )


def test_threshold_configuration_is_frozen_without_python_decision_path():
    state = ThresholdState(1, 0, "long_only")
    assert asdict(state) == {
        "entry": 1, "exit": 0, "side_mode": "long_only",
        "quantity_rounding_policy": "floor_to_lot",
        "threshold_mode": "absolute", "quantile_entry": 0.8,
        "quantile_exit": 0.6,
    }
    assert not hasattr(state, "direction")
    with pytest.raises(ValueError): ThresholdState(1, 2)


def test_threshold_quantile_hysteresis_is_checked_at_the_strategy_boundary():
    valid = ThresholdState(
        0, 0, threshold_mode="cross_section_quantile",
        quantile_entry=0.8, quantile_exit=0.6,
    )
    assert valid.quantile_entry == 0.8
    assert valid.quantile_exit == 0.6
    with pytest.raises(ValueError, match="exit quantile"):
        ThresholdState(
            0, 0, threshold_mode="cross_section_quantile",
            quantile_entry=0.4, quantile_exit=0.7,
        )
