"""Page- and run-scoped Alpha factor evaluation state."""

from __future__ import annotations

import logging
import threading
import uuid
from collections import defaultdict
from typing import TYPE_CHECKING, Any, Optional, Sequence

from tools.data.types import UniqueNameObject

if TYPE_CHECKING:
    from server.identity.principal import Principal
    from tools.data.types import DataTime
    from tools.factors.adapters.alpha.evaluation.factor import Factor
    from tools.factors.adapters.alpha.evaluation.run_result import FactorRunResult
    from tools.products.Product import Product


class FactorEvaluationSession(UniqueNameObject):
    """One isolated factor-evaluation context and its result cache.

    Alpha owns expression evaluation. This session supplies the selected data,
    run window and result storage consumed by TradeResearch adapters.
    """

    def __new__(cls, alias: Optional[str] = None, *args, user=None, **kwargs):
        core_alias = alias if alias else cls.__name__
        if user is not None:
            user_name = getattr(user, "alias", str(user))
            core_alias = f"{user_name}:{core_alias}"
        name = f"{cls.__name__}:{core_alias}:{uuid.uuid4().hex}"
        kwargs.pop("name", None)
        instance = super().__new__(cls, name=name, alias=core_alias, **kwargs)
        instance.name = name
        return instance

    def __init__(
        self,
        products: Sequence["Product"],
        alias: Optional[str] = None,
        start_dt: Optional["DataTime"] = None,
        end_dt: Optional["DataTime"] = None,
        user: Optional["Principal"] = None,
    ) -> None:
        if hasattr(self, "_initialized"):
            return

        super().__init__(name=self.name, alias=self.alias)
        self.products: set["Product"] = set(products)
        self.factors: list["Factor"] = []
        self.results: dict["Factor", "FactorRunResult"] = {}
        self._results_lock = threading.RLock()
        self.start_dt = start_dt
        self.end_dt = end_dt
        self.start_date = start_dt.ts if start_dt is not None and end_dt is not None else None
        self.end_date = end_dt.ts if start_dt is not None and end_dt is not None else None
        self.user = user

        self.selected_paths: list[str] = []
        self.label = ""
        self.product_group = ""
        self.product_group_template_id = ""
        self.selection_source_type = ""
        self.selection_source_key = ""
        self.product_selection = None
        self._page_uuid: Optional[str] = None

        logging.getLogger("traderesearch.factor_evaluation").info(
            "factor_evaluation_session_initialized",
            extra={"session_alias": self.alias, "product_count": len(self.products)},
        )

    def _get_result(self, factor: Any) -> Any:
        from tools.factors.adapters.alpha.evaluation.run_result import FactorRunResult

        with self._results_lock:
            if factor not in self.results:
                self.results[factor] = FactorRunResult(factor=factor)
            return self.results[factor]

    def discard_result(self, factor: Any, *, clear_factor: bool = True) -> None:
        with self._results_lock:
            result = self.results.pop(factor, None)
        if result is not None:
            result.clear_caches()
        if clear_factor:
            factor.clear()

    def delete(self) -> None:
        """Release only this session's references and cached result frames."""
        with self._results_lock:
            results = list(self.results.values())
            self.results.clear()
        for result in results:
            result.clear_caches()
        self.factors.clear()
        self.products.clear()
        self.selected_paths.clear()
        self.product_selection = None
        self.user = None

    def calc_factor(
        self, factors: Any, warmup_window: Any = None, intermediates=(),
        session_calendar: Any = None,
    ) -> None:
        from tools.data.types import DataFreq
        from tools.factors.adapters.alpha.evaluation.factor import Factor
        from tools.factors.PrecomputedFactorArtifact import PrecomputedFactorArtifact
        from tools.factors.adapters.alpha.execution.batch import evaluate_factors
        from tools.factors.adapters.alpha.evaluation.source_frequency import resolve_source_frequency

        if isinstance(factors, Factor):
            factors = [factors]
        else:
            factors = list(factors)
        self.factors = factors

        compatible: dict[DataFreq, list[Factor]] = defaultdict(list)
        artifacts: list[PrecomputedFactorArtifact] = []
        for factor in factors:
            if isinstance(factor, Factor):
                freq = resolve_source_frequency(factor, self.products)
                compatible[freq].append(factor)
            elif isinstance(factor, PrecomputedFactorArtifact):
                artifacts.append(factor)
            else:
                raise TypeError(
                    "calc_factor accepts Alpha Factor instances or frozen "
                    f"PrecomputedFactorArtifact values, got {type(factor).__name__}"
                )

        for freq, batch in compatible.items():
            evaluate_factors(
                batch, products=self.products, freq=freq,
                start_dt=self.start_dt, end_dt=self.end_dt,
                warmup_window=warmup_window, session_calendar=session_calendar,
                **({"intermediates": intermediates} if intermediates else {}),
            )

        for artifact in artifacts:
            artifact.evaluate(
                self.products, start_dt=self.start_dt, end_dt=self.end_dt,
            )
