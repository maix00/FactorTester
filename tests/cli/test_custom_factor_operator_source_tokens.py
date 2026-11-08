from tools.cli.modules.custom_factors.controller import _source_operator_tokens


def test_canonical_alpha_rolling_calls_match_rolling_plan_nodes() -> None:
    source = """
value = CLOSE.rolling(20).semantics(min_periods=10).linreg_slope()
other = value.rolling(5).corr(OPEN)
"""

    assert _source_operator_tokens(source) == [
        "rolling_corr",
        "rolling_linreg_slope",
    ]


def test_non_rolling_method_names_do_not_look_like_rolling_operators() -> None:
    assert _source_operator_tokens("value.mean() + value.max()") == []
