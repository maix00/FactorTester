"""NautilusTrader integration boundary for FactorTester business services.

No NautilusTrader module is imported during Manager or Flask application startup.
The package is optional until a dedicated execution service enables this bridge.
"""

def native_capabilities():
    """Load optional engine capabilities only when a caller asks for them."""
    from .capabilities import native_capabilities as implementation

    return implementation()


def export_backtest_reports(*args, **kwargs):
    """Load report dependencies only when a replay exports reports."""
    from .reports import export_backtest_reports as implementation

    return implementation(*args, **kwargs)

__all__ = ["export_backtest_reports", "native_capabilities"]
