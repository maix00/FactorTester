"""Output choices registered by the Nautilus backtest runner."""

MARKET_BARS = "backtest_market_bars"
MARKET_BARS_MANIFEST = "market_bars_manifest.json"
RESTING_PRICES = "backtest_resting_prices"
RESTING_PRICES_FILE = "resting_prices.csv.gz"
PORTFOLIO_EQUITY = "backtest_portfolio_equity"
PORTFOLIO_EQUITY_FILE = "portfolio_equity.json"

NATIVE_REPORT_FILES = {
    PORTFOLIO_EQUITY: ("账户净值", "Portfolio equity", PORTFOLIO_EQUITY_FILE),
    MARKET_BARS: ("回放行情", "Replay market bars", MARKET_BARS_MANIFEST),
    RESTING_PRICES: ("挂单价格", "Resting order prices", RESTING_PRICES_FILE),
    "backtest_report": ("回测报告", "Backtest report", "tearsheet.html"),
    "backtest_orders": ("订单账本", "Order ledger", "orders.csv"),
    "backtest_fills": ("成交账本", "Fill ledger", "fills.csv"),
    "backtest_order_events": ("订单事件", "Order events", "order_events.csv"),
    "backtest_positions": ("持仓账本", "Position ledger", "positions.csv"),
    "backtest_account": ("账户账本", "Account ledger", "account.csv"),
    "backtest_turnover": ("换手率", "Turnover", "turnover.csv"),
}
FACTOR_SERIES = "backtest_factor_series"
FACTOR_SERIES_FILE = "factor_series.jsonl.gz"
FACTOR_SERIES_MANIFEST = "factor_series_manifest.json"
NATIVE_BACKTEST_OUTPUT_NAMES = frozenset(NATIVE_REPORT_FILES) | {FACTOR_SERIES}


def native_backtest_definitions():
    descriptors = {
        **NATIVE_REPORT_FILES,
        FACTOR_SERIES: ("因子序列", "Factor series", FACTOR_SERIES_FILE),
    }
    return {
        name: {
            "label": label, "label_en": label_en,
            "formats": [file.partition(".")[2]],
            "presentation": "chart" if name == PORTFOLIO_EQUITY else "download",
            "viewer": "equity_curve" if name == PORTFOLIO_EQUITY else "download",
            "before_run": True, "after_run": False,
            "artifacts": (
                [file, FACTOR_SERIES_MANIFEST] if name == FACTOR_SERIES
                else [file, f"{file}.gz"] if file.endswith(".csv") else [file]
            ),
            "receipt_artifact": "nautilus_receipt.json" if name != FACTOR_SERIES else FACTOR_SERIES_MANIFEST,
        }
        for name, (label, label_en, file) in descriptors.items()
    }
