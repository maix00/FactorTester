"""TradeResearch compatibility facade for Alpha's Rust signal node."""

from __future__ import annotations

from typing import Any

import pandas as pd
from alpha.factor import SignalAlign as AlphaSignalAlign

from alpha.factor import FactorExpr
from tools.factors.adapters.alpha.expression import TradeResearchFactorExpr


class SignalAlign(TradeResearchFactorExpr, AlphaSignalAlign):
    """Preserve TradeResearch identity while Alpha owns signal semantics."""

    op = "SIGNAL_ALIGN"
    _presentation_kind = "SignalAlign"

    def __init__(
        self,
        operand: FactorExpr,
        signal_freq: Any,
        scope: Any = None,
        basepoint: str = "last",
        scope_anchor: str = "start",
        daily_basepoint: str | None = None,
        end_session_skip: bool = False,
        end_session_gap: Any = pd.Timedelta("3h"),
        include_current: bool = True,
        partial: str = "drop",
    ) -> None:
        # Before Alpha owned the node, the third positional argument was the
        # basepoint. Keep that public spelling while also accepting Alpha's
        # source-scope positional form during parameter resolution.
        if isinstance(scope, str) and scope in {"last", "first"}:
            basepoint, scope = scope, None
        AlphaSignalAlign.__init__(
            self,
            operand,
            signal_freq,
            scope=scope,
            basepoint=basepoint,
            scope_anchor=scope_anchor,
            daily_basepoint=daily_basepoint,
            end_session_skip=end_session_skip,
            end_session_gap=end_session_gap,
            include_current=include_current,
            partial=partial,
        )
    @property
    def operands(self) -> tuple[FactorExpr, ...]:
        return self._operands

    def _structural_key(self) -> tuple[Any, ...]:
        # Keep existing factor:v2 identity stable for the host's historical
        # expression references. Non-default Alpha scope controls extend it.
        key = (
            "alpha.factor.CompositeExpr", self.op,
            tuple(item._structural_key() for item in self.operands),
            "signal_freq", str(self.signal_freq),
            "basepoint", str(self.basepoint),
            "daily_basepoint", str(self.daily_basepoint),
            "end_session_skip", self.end_session_skip,
            "end_session_gap", str(self.end_session_gap),
        )
        if (
            self.scope is None and self.scope_anchor == "start"
            and self.include_current and self.partial == "drop"
        ):
            return key
        return key + ("alpha_scope", AlphaSignalAlign._structural_key(self))

    def _presentation_fields(self):
        return "SignalAlign", {"operands": self.operands}

    @property
    def op_name(self) -> str:
        return f"SIGNAL@{self.signal_freq}"
