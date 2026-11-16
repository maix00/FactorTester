import pytest

from server.jobs.planning.nautilus_strategy_families import freeze_strategy_families


def test_threshold_family_is_frozen_into_trade_research_plan():
    data = {
        "strategy_specs": [{
            "strategy_id": "test-strategy",
            "strategy_kind": "threshold",
            "parameters": {"entry": 0.5, "exit": 0.5},
            "requirements": {"factor_bindings": {"signal": "factor:v2:abc"}},
            "data": {"products": ["AL.SHF"]},
        }],
    }
    shared = {"factors": [{"alias": "momentum", "ref": "factor:v2:abc"}]}
    block = freeze_strategy_families(data["strategy_specs"], shared)[0]
    assert block == {
        "kind": "threshold",
        "strategy_id": "test-strategy",
        "family_id": "threshold",
        "parameters": {
            "threshold_mode": "absolute",
            "entry_threshold": 0.5,
            "exit_threshold": 0.5,
            "quantile_entry": 0.8,
            "quantile_exit": 0.6,
            "side_mode": "long_short",
            "quantity_rounding_policy": "floor_to_lot",
        },
        "factor_roles": {
            "signal": {"alias": "momentum", "ref": "factor:v2:abc"},
        },
        "products": ["AL.SHF"],
    }


def test_group_family_is_frozen_into_trade_research_plan():
    data = {
        "strategy_specs": [{
            "strategy_id": "test-strategy",
            "strategy_kind": "cross_sectional_group",
            "parameters": {"split_count": 5, "group_index": 1},
            "factor_bindings": {"signal": "factor:v2:abc"},
            "data": {"products": ["AL.SHF"]},
        }],
    }
    shared = {"factors": [{"alias": "momentum", "ref": "factor:v2:abc"}]}
    block = freeze_strategy_families(data["strategy_specs"], shared)[0]
    assert block["kind"] == "cross_sectional_group"
    assert block["parameters"] == {
        "split_count": 5,
        "group_index": 1,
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


def test_all_frozen_public_factor_families_are_preserved():
    ref='factor:v2:'+'a'*43
    specs=[dict(strategy_id=f'Group-{i}',strategy_kind='factor_template',template_kind='cross_sectional_group',
                parameters={'split_count':2,'group_index':i},factor_bindings={'signal':ref}) for i in (1,2)]
    result=freeze_strategy_families(specs,{'factors':[{'ref':ref,'alias':'mean'}]})
    assert [x['strategy_id'] for x in result]==['Group-1','Group-2']
    assert [x['parameters']['group_index'] for x in result]==[1,2]
    assert all(x['factor_roles']=={'signal':{'ref':ref,'alias':'mean'}} for x in result)


@pytest.mark.parametrize("alias", ["", "missing", "duplicate", "unique"])
def test_alias_cannot_supply_the_explicit_signal_role(alias):
    specs = [{
        "strategy_id": "threshold", "strategy_kind": "threshold", "data": {"factor": alias},
    }]
    factors = [
        {"ref": "factor:v2:first", "alias": "duplicate"},
        {"ref": "factor:v2:second", "alias": "duplicate"},
        {"ref": "factor:v2:third", "alias": "unique"},
    ]
    with pytest.raises(ValueError, match="requires an explicit signal factor role"):
        freeze_strategy_families(specs, {"factors": factors})


def test_explicit_factor_binding_must_belong_to_the_frozen_run():
    specs = [{
        "strategy_id": "threshold", "strategy_kind": "threshold",
        "factor_roles": {"signal": {"ref": "factor:v2:from-another-run"}},
    }]
    with pytest.raises(ValueError, match="in this RunSpec"):
        freeze_strategy_families(specs, {"factors": [{"ref": "factor:v2:own", "alias": "own"}]})
