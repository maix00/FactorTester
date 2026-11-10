"""Executable modules retained by the compatibility engine.

Each module: one file, one class, no mutual imports.
The compatibility engine consumes the explicit class catalog in
``tools.testers.backtest.modules.catalog``.
"""

from .base import ExecutableModule
from .fee import FeeModule
from .slippage import SlippageModule
from .volume_capacity import VolumeCapacityMode
from .margin import MarginModule
from .order_construct import OrderConstructModule
from .cash_rescale import LedgerCashConstraintModule

__all__ = [
    "ExecutableModule",
    "FeeModule",
    "SlippageModule",
    "VolumeCapacityMode",
    "MarginModule",
    "OrderConstructModule",
    "LedgerCashConstraintModule",
]
