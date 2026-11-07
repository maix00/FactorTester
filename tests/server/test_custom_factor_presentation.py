from alpha.factor import ColumnRef, FactorParam, term_spread

from server.modules.custom_factors.presentation.operator_catalog import operator_groups
from server.modules.custom_factors.presentation.visual_graph import (
    factor_expr_to_visual_graph,
)
from tools.data.types import DataColumn


def _nodes_by_id(graph):
    return {node["id"]: node for node in graph["nodes"]}


def test_alpha_expression_serializes_to_visual_graph_with_shared_nodes() -> None:
    close = ColumnRef(DataColumn.CLOSE_ADJUSTED)
    shared = close.rolling(3).mean().as_intermediate("Base")
    graph = factor_expr_to_visual_graph(shared + shared)

    nodes = _nodes_by_id(graph)
    rolling_nodes = [node for node in nodes.values() if node["key"] == "rolling_mean"]
    plus = next(node for node in nodes.values() if node["key"] == "+")

    assert graph["root_id"] == nodes[graph["root_id"]]["id"]
    assert len(rolling_nodes) == 1
    assert rolling_nodes[0]["params"]["intermediate_name"] == "Base"
    assert plus["inputs"] == [rolling_nodes[0]["id"], rolling_nodes[0]["id"]]


def test_alpha_parameter_ref_is_rendered_as_a_parameter_leaf() -> None:
    window = FactorParam("Window", default_value=5)
    expression = ColumnRef(DataColumn.CLOSE_ADJUSTED).rolling(window).mean()
    graph = factor_expr_to_visual_graph(expression)

    parameter = next(
        node for node in graph["nodes"] if node["params"].get("alias") == "Window"
    )
    rolling = next(node for node in graph["nodes"] if node["key"] == "rolling_mean")

    assert parameter["key"] == "DataColumnParam"
    assert parameter["params"]["default_value"] == "5"
    assert rolling["inputs"][-1] == parameter["id"]


def test_alpha_term_structure_node_keeps_price_column_input() -> None:
    graph = factor_expr_to_visual_graph(term_spread(column="CLOSE_ADJUSTED"))

    term = next(node for node in graph["nodes"] if node["key"] == "term_spread")
    column = next(
        node
        for node in graph["nodes"]
        if node["cat"] == "leaf" and node["label"] == "CLOSE_ADJUSTED"
    )

    assert term["cat"] == "termStructure"
    assert term["inputs"][-1] == column["id"]


def test_operator_catalog_returns_detached_values() -> None:
    groups = operator_groups()
    groups[0]["operators"].clear()

    assert operator_groups()[0]["operators"]
