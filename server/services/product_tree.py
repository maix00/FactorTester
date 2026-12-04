"""Build product trees and serialize their catalog nodes."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, List, cast
from tools.products.Futures import FuturesContract
import settings as Settings


def build_classifier_tree(objects):
    """Build the category-free tree from concrete Product class lineages.

    Category projections are optional views over this tree.  The base catalog
    keeps only stable classifier classes so an omitted Category never means
    "show every registered Category at once".
    """
    from tools.products.Product import Product
    from tools.products.categories.Category import CategoryTree

    tree = {Product: {}}
    for product in objects:
        if not isinstance(product, Product):
            raise TypeError("classifier tree requires Product objects")
        lineage = [
            candidate
            for candidate in reversed(type(product).__mro__)
            if (
                isinstance(candidate, type)
                and issubclass(candidate, Product)
                and not candidate.__dict__.get(
                    "_is_hidden_product_tree_class", False
                )
            )
        ]
        current = tree[Product]
        for product_class in lineage[1:]:
            current = current.setdefault("$SUBCLASS$", {}).setdefault(
                product_class, {}
            )
        current.setdefault("$OBJECTS$", []).append(product)
    return CategoryTree(tree)


def serialize_product_tree(tree_dict, checkbox_default=True):
    def iter_child_entries(value):
        entries = []
        processed_keys = set()
        if isinstance(value, dict) and "$SUBCLASS$" in value:
            sub_dict = value["$SUBCLASS$"]
            if isinstance(sub_dict, dict):
                for subkey, subval in sorted(sub_dict.items(), key=lambda x: str(x[0]) if not isinstance(x[0], type) else x[0].__name__):
                    if subkey not in ("$SUBCLASS$", "$OBJECTS$"):
                        entries.append((subkey, subval))
                processed_keys.update(sub_dict.keys())
        if isinstance(value, dict):
            for k, v in sorted(value.items(), key=lambda x: str(x[0]) if not isinstance(x[0], type) else x[0].__name__):
                if k in ("$SUBCLASS$", "$OBJECTS$") or k in processed_keys:
                    continue
                entries.append((k, v))
        return entries

    def build_nodes(key, value, path):
        if isinstance(key, type) and bool(key.__dict__.get('_is_hidden_product_tree_class', False)):
            flattened = []
            for child_key, child_val in iter_child_entries(value):
                flattened.extend(build_nodes(child_key, child_val, path))
            return flattened

        key_str = str(key) if not isinstance(key, type) else key.__name__
        current_path = f"{path}/{key_str}" if path else key_str
        child_nodes = []
        total_product_count = 0
        for child_key, child_val in iter_child_entries(value):
            child_results = build_nodes(child_key, child_val, current_path)
            child_nodes.extend(child_results)
            for cn in child_results:
                count = cn.get('_product_count', 0)
                if count:
                    total_product_count += count

        has_objects = isinstance(value, dict) and "$OBJECTS$" in value and bool(value["$OBJECTS$"])
        direct_product_count = len(value["$OBJECTS$"]) if has_objects else 0
        total_product_count += direct_product_count

        has_subclass = isinstance(value, dict) and "$SUBCLASS$" in value and bool(value["$SUBCLASS$"])
        node = {"title": key_str, "key": current_path, "checkbox": checkbox_default}
        if child_nodes:
            node["folder"] = True
            node["lazy"] = False
            node["children"] = child_nodes
            if not has_objects or has_subclass:
                node["expanded"] = True
            if has_objects:
                node["desc"] = f"{direct_product_count} 个产品"
                product_folder = {
                    "title": "Product Lists",
                    "key": current_path + "/_products",
                    "folder": True,
                    "lazy": True,
                    "checkbox": False,
                }
                node["children"].insert(0, product_folder)
            elif total_product_count > 0:
                node["desc"] = f"{total_product_count} 个产品"
            else:
                node['checkbox'] = False
        elif has_objects:
            node["folder"] = True
            node["lazy"] = True
            node["desc"] = f"{direct_product_count} 个产品"
        else:
            node["folder"] = False
            node["lazy"] = False
        node["_product_count"] = total_product_count
        return [node]

    top_nodes = []
    for key, value in sorted(tree_dict.items(), key=lambda x: str(x[0]) if not isinstance(x[0], type) else x[0].__name__):
        if key not in ("$SUBCLASS$", "$OBJECTS$"):
            top_nodes.extend(build_nodes(key, value, ""))
    return top_nodes


def find_node_by_path(tree_dict, path_parts):
    def iter_child_entries(current):
        if not isinstance(current, dict):
            return []
        entries = []
        for key, value in current.items():
            if key in ('$SUBCLASS$', '$OBJECTS$'):
                continue
            entries.append((key, value))
        sub_dict = current.get('$SUBCLASS$')
        if isinstance(sub_dict, dict):
            for key, value in sub_dict.items():
                if key in ('$SUBCLASS$', '$OBJECTS$'):
                    continue
                entries.append((key, value))
        return entries

    def find_child(current, part):
        entries = iter_child_entries(current)
        for key, value in entries:
            key_str = str(key) if not isinstance(key, type) else key.__name__
            if key_str == part:
                return value
        for key, value in entries:
            if isinstance(key, type) and bool(key.__dict__.get('_is_hidden_product_tree_class', False)) and isinstance(value, dict):
                found = find_child(value, part)
                if found is not None:
                    return found
        return None

    flag = False
    original_path_parts = path_parts.copy()
    if len(path_parts) >= 2 and path_parts[-2] == '_products':
        path_parts = path_parts[:-2]
        flag = True
    current = tree_dict
    for part in path_parts:
        if len(current) == 1 and '$OBJECTS$' in current:
            flag = True
            break
        matched = find_child(current, part)
        if matched is None:
            return None
        if not isinstance(matched, dict):
            return None
        current = matched
    if flag:
        assert '$OBJECTS$' in current and isinstance(current['$OBJECTS$'], list), \
            f"路径 {original_path_parts} 指向的节点没有 $OBJECTS$ 列表"
        current = current['$OBJECTS$']
        for obj in current:
            if obj.name == original_path_parts[-1]:
                return obj
        return None
    return current


def get_minimal_paths(paths):
    filtered = [p for p in paths if not p.endswith('/_products')]
    filtered.sort(key=len)
    result = []
    for p in filtered:
        if not any(p.startswith(r + '/') or p == r for r in result):
            result.append(p)
    return result


def _future_code_exchange(future):
    code = str(getattr(future, 'code', '')).upper()
    alias = str(getattr(future, 'alias', getattr(future, 'name', '')))
    exchange = alias.split('.')[1].split('@')[0].upper() if '.' in alias else ''
    return (code, exchange) if code and exchange else None


def _contract_code_exchange(contract, exchange_map):
    name = str(getattr(contract, 'name', getattr(contract, 'alias', contract)))
    if '|' in name:
        parts = name.split('|')
        if len(parts) >= 3:
            exchange = exchange_map.get(parts[0], parts[0]).upper()
            code = parts[2].upper()
            return code, exchange

    match = re.match(r'^([A-Za-z]+)\d+\.?([A-Za-z]+)?', name)
    if match:
        code = match.group(1).upper()
        exchange = exchange_map.get(match.group(2) or '', match.group(2) or '').upper()
        return (code, exchange) if exchange else None
    return None


def build_submission_tree():
    """Single-factor product tree: product categories + CN futures contracts."""
    try:
        from sources.LocalCNFutures.CNFutures import (
            CNFuturesContract,
            CNFuturesSectorNightTimeCategory,
            exchange_map,
            get_all_futures_contract,
        )
        from tools.products.Futures import (
            make_contract_category_from_futures_category,
            map_contracts_to_futures,
        )
        from tools.products.Product import Product
        from tools.products.categories.Category import combine_trees

        product_tree = Settings.get_cat_tree()
        contracts = list(get_all_futures_contract())
        futures = Settings.get_all_products()

        contract_to_future = map_contracts_to_futures(
            cast(List[FuturesContract], contracts),
            futures,
            contract_key=lambda c: _contract_code_exchange(c, exchange_map),
            futures_key=_future_code_exchange,
        )

        contracts_fc = cast(List[FuturesContract], contracts)
        category = make_contract_category_from_futures_category(
            CNFuturesSectorNightTimeCategory,
            CNFuturesContract,
            contracts_fc,
            contract_to_future,
        )
        contract_tree = category.get_tree_with_parents(
            all_objects=cast(List[Any], contracts),
            ancester=Product,
        )
        return combine_trees(product_tree, contract_tree).tree
    except Exception:
        return Settings.get_cat_tree().tree


@lru_cache(maxsize=1)
def get_submission_tree():
    """Resolve the submission catalog only for an actual product-path request."""
    return build_submission_tree()
