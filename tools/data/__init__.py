"""Data utilities with lazy access to the market-data views."""

from importlib import import_module

__all__ = ["ProductDataView", "types"]


def __getattr__(name: str):
    if name == "types":
        return import_module(".types", __name__)
    if name == "ProductDataView":
        from .views import ProductDataView

        return ProductDataView
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
