from tools.factors.factor_tester_state import FactorTesterState


def test_factor_workspace_state_does_not_retain_legacy_backtest_account():
    state = FactorTesterState(products=[], alias="group_test")

    assert not hasattr(state, "account")
    assert not hasattr(state, "all_products")
    assert not hasattr(state, "group_calendar_freq")
    assert not hasattr(state, "sift_product_by_empty_data_bool")
