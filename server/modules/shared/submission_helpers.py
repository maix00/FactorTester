"""Helpers for submission routes."""

from __future__ import annotations

from functools import lru_cache
from typing import Iterable, Sequence, Union

import server.services.page_runtime as runtime_state
from server.modules.products.product_path_selection import resolve_selection_products
from server.services.product_tree import tree


# ── 通用产品解析 ──────────────────────────────────────────────────


def resolve_products(
    source: Union[object, list[str], Iterable],
    *attrs: str,
) -> tuple[list[str], list[dict]]:
    """从多种来源解析产品并提取指定属性（与具体产品类别无关）.

    source 可以是:
      - 求值会话 (有 selected_paths 或 products 属性)
      - 路径列表 (如 ['Futures/IF', '-Futures/IF/IF2506'])
      - 产品对象迭代器

    正负路径: 通过 resolve_selection_products 处理, '-prefix' 路径会被排除.

    Returns:
      (canonical_paths, [{attr: val, ...}, ...])
    """
    paths, products_objs = _resolve_source(source)
    return paths, [product_attrs(p, *attrs) for p in products_objs]


def _resolve_source(source) -> tuple[list[str], list]:
    """分发 source 类型, 返回 (paths, product_objects)."""
    # 求值会话: 优先 selected_paths, 其次 products
    paths = getattr(source, 'selected_paths', None)
    if paths:
        return resolve_selection_products(paths, tree)

    products = getattr(source, 'products', None)
    if products:
        return [], sorted(products, key=lambda p: getattr(p, 'name', str(p)))

    # 路径列表 (list of str)
    if isinstance(source, list) and source and isinstance(source[0], str):
        return resolve_selection_products(source, tree)

    # 求值会话有 selected_paths/products 但都是空的 → 兜底空列表
    if paths is not None or products is not None:
        return [], []

    # 其他可迭代 → 视为产品对象序列
    try:
        prod_list = list(source)
        return [], sorted(prod_list, key=lambda p: getattr(p, 'name', str(p)))
    except TypeError:
        return [], []


def product_attrs(p, *attrs: str) -> dict:
    """从产品对象按需提取属性, 纯 getattr, 不绑定任何产品类别."""
    result = {}
    for a in attrs:
        val = getattr(p, a, '')
        if a == 'desc' and (not val or val == getattr(p, 'name', '')):
            val = _openctp_product_desc(getattr(p, 'name', str(p))) or val
        result[a] = '' if val is None else val
    return result


_EXCHANGE_SHORT_TO_OPENCTP = {
    "CFE": "CFFEX",
    "CFFEX": "CFFEX",
    "CZC": "CZCE",
    "CZCE": "CZCE",
    "DCE": "DCE",
    "GFE": "GFEX",
    "GFEX": "GFEX",
    "INE": "INE",
    "SHF": "SHFE",
    "SHFE": "SHFE",
}


@lru_cache(maxsize=512)
def _openctp_product_desc(product_name: str) -> str:
    """Return product Chinese name from the OpenCTP SQLite cache only."""
    if not product_name:
        return ""
    code, _, exchange_short = str(product_name).partition(".")
    product_id = code.upper()
    exchange_id = _EXCHANGE_SHORT_TO_OPENCTP.get(exchange_short.upper())
    try:
        from sources.OpenCTP.products import load_products_list

        rows = load_products_list()
    except Exception:
        return ""
    if exchange_id:
        for row in rows:
            if str(row.get("ExchangeID", "")).upper() == exchange_id and str(row.get("ProductID", "")).upper() == product_id:
                return str(row.get("ProductName") or "")
    for row in rows:
        if str(row.get("ProductID", "")).upper() == product_id:
            return str(row.get("ProductName") or "")
    return ""


# ── submission 专用 ───────────────────────────────────────────────


def submission_to_dict(session):
    """Convert a ProductPathSelection or evaluation session to frontend data."""
    if hasattr(session, "to_submission_dict") and hasattr(session, "products"):
        base = session.to_submission_dict()
        _, products_list = resolve_products(session.products, 'name', 'desc')
        base.update({
            'name': base.get('id', ''),
            'product_count': len(products_list),
            'products': products_list,
            'evaluation_session_serial': f"#{base.get('id', '')}",
        })
        return base

    core_id = session.alias.split(':', 1)[-1] if ':' in session.alias else session.alias

    selected_paths = getattr(session, 'selected_paths', None) or []
    _, products_list = resolve_products(session, 'name', 'desc')

    return {
        'id':                   core_id,
        'name':                 session.name,
        'product_count':        len(products_list),
        'selected_paths':       selected_paths,
        'products':             products_list,
        'evaluation_session_serial': f"#{core_id}" if core_id.isdigit() else session.alias,
        'label':                getattr(session, 'label', '') or '',
        'product_group':        getattr(session, 'product_group', '') or '',
        'source_type':          getattr(session, 'selection_source_type', '') or 'factor_evaluation_session',
        'source_key':           getattr(session, 'selection_source_key', '') or '',
    }


def resolve_products_from_paths(raw_paths: list[str]):
    """Return canonical paths and included products after explicit exclusions."""
    return resolve_selection_products(raw_paths, tree)


# 把基于服务端产品树的解析器注入领域对象 ProductPathSelection（位于 tools 层），
# 使该对象不反向依赖 server。本模块在 server 启动早期被导入。
from tools.products.product_path_selection import set_product_resolver as _set_pps_resolver
_set_pps_resolver(resolve_products_from_paths)


def valid_submissions(page_uuid=None):
    """Return active product selections, with live evaluation sessions as fallback."""
    if not page_uuid:
        return []
    selections = runtime_state.iter_page_objects(runtime_state.PRODUCT_SELECTION, page_uuid=page_uuid)
    if selections:
        return [
            selection for selection in selections
            if getattr(selection, 'selected_paths', None)
            or getattr(selection, 'products', None)
        ]
    sessions = runtime_state.iter_page_objects(
        runtime_state.FACTOR_EVALUATION_SESSION, page_uuid=page_uuid,
    )
    return [
        session for session in sessions
        if (getattr(session, 'selected_paths', None) and len(session.selected_paths) > 0)
        or (session.products and len(session.products) > 0)
    ]


def submissions_payload(page_uuid=None):
    """Standard submissions list payload for frontend sync."""
    return [submission_to_dict(item) for item in valid_submissions(page_uuid)]
