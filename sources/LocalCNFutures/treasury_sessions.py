"""Exchange-specified final trading session for Local T/TL futures."""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

# CFFEX product trading rules, article 11. Last trading dates come from the
# lifecycle data, including dates moved by a holiday or exceptional ruling.
_TRADING_RULES = {
    ("CFFEX", "T"): "https://www.e-cffex.com.cn/u/cms/www/202007/08152235b2ys.pdf",
    ("CFFEX", "TL"): "https://www.cffex.com.cn/u/cms/www/202304/14161906s97c.pdf",
}


def final_treasury_session(exchange: str, product: str, last_trading_day: date) -> tuple[int, str] | None:
    """Return the inclusive final executable Bar end and its rule provenance."""
    source = _TRADING_RULES.get((exchange, product))
    if source is None:
        return None
    close = datetime.combine(last_trading_day, time(11, 30), tzinfo=ZoneInfo("Asia/Shanghai"))
    return int(close.timestamp()) * 10**9, source
