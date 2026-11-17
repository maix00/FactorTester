"""Present product names and descriptions in factor-analysis outputs."""

from functools import lru_cache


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
