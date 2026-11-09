from server.jobs.planning.research_execution import _strategy_execution_block


def test_threshold_family_is_frozen_into_trade_research_plan():
    data = {
        "strategy_specs": [{
            "strategy_kind": "threshold",
            "parameters": {"entry": 0.5, "exit": 0.5},
            "data": {
                "factor": "momentum",
                "products": ["AL.SHF"],
            },
        }],
    }
    shared = {"factors": [{"alias": "momentum", "ref": "factor:v2:abc"}]}
    block = _strategy_execution_block(data, shared)
    assert block == {
        "kind": "threshold",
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
            "factor": {"alias": "momentum", "ref": "factor:v2:abc"},
        },
        "products": ["AL.SHF"],
    }


def test_group_family_is_frozen_into_trade_research_plan():
    data = {
        "strategy_specs": [{
            "strategy_kind": "cross_sectional_group",
            "parameters": {"split_count": 5, "group_index": 1},
            "data": {"factor": "momentum", "products": ["AL.SHF"]},
        }],
    }
    shared = {"factors": [{"alias": "momentum", "ref": "factor:v2:abc"}]}
    block = _strategy_execution_block(data, shared)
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
    from server.jobs.planning.research_execution import _strategy_execution_blocks
    ref='factor:v2:'+'a'*43
    specs=[dict(strategy_id=f'Group-{i}',strategy_kind='factor_template',template_kind='cross_sectional_group',
                parameters={'split_count':2,'group_index':i},factor_bindings={'signal':ref}) for i in (1,2)]
    result=_strategy_execution_blocks({'strategy_specs':specs},{'factors':[{'ref':ref,'alias':'mean'}]})
    assert [x['strategy_id'] for x in result]==['Group-1','Group-2']
    assert [x['parameters']['group_index'] for x in result]==[1,2]
    assert all(x['factor_roles']=={'signal':{'ref':ref,'alias':'mean'}} for x in result)
