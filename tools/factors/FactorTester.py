# Page/run scoped state and result cache used while Alpha evaluates factor DAGs.
# Backtests and trade accounting execute through the Nautilus bridge; this
# object does not own an execution loop or factor math.
import uuid
from typing import TYPE_CHECKING, Any, Optional, Sequence

from tools.data.types import UniqueNameObject
from tools.data.types.time_index import signal_time_value as _signal_time

from tools.factors.factor_tester_state import FactorTesterState
from tools.factors.runtime_context import _active_tester, _active_user_prefix

if TYPE_CHECKING:
    from server.identity.principal import Principal
    from tools.data.types import DataTime
    from tools.factors.FactorTester import FactorTester
    from tools.products.Product import Product

def _align_ts(lhs: Any, rhs: Any) -> Any:
    """将 lhs 时区对齐到 rhs；若任一非 Timestamp 则原样返回 lhs。"""
    import pandas as pd
    rhs = _signal_time(rhs)
    if not isinstance(rhs, pd.Timestamp):
        try:
            rhs = pd.Timestamp(rhs)
        except Exception:
            return lhs
    if isinstance(lhs, pd.Timestamp) and isinstance(rhs, pd.Timestamp):
        if lhs.tzinfo is None and rhs.tzinfo is not None:
            return lhs.tz_localize(rhs.tz)
        if lhs.tzinfo is not None and rhs.tzinfo is None:
            return lhs.tz_localize(None)
        if lhs.tzinfo is not None and rhs.tzinfo is not None:
            return lhs.tz_convert(rhs.tz)
    return lhs


def _forward(attr_name: str) -> property:
    """生成一个转发到 self.state.{attr_name} 的可读可写 property。"""
    def getter(self):
        return getattr(self.state, attr_name)

    def setter(self, value):
        setattr(self.state, attr_name, value)

    return property(getter, setter)


class FactorTester(UniqueNameObject):
    # Explicit state forwarding keeps factor callers independent from storage.
    products = _forward("products")
    factors = _forward("factors")
    results = _forward("results")
    start_dt = _forward("start_dt")
    end_dt = _forward("end_dt")
    start_date = _forward("start_date")
    end_date = _forward("end_date")
    selected_paths = _forward("selected_paths")
    user = _forward("user")
    label = _forward("label")
    product_group = _forward("product_group")
    product_group_template_id = _forward("product_group_template_id")
    selection_source_type = _forward("selection_source_type")
    selection_source_key = _forward("selection_source_key")
    product_selection = _forward("product_selection")
    _page_uuid = _forward("_page_uuid")

    def __new__(cls, alias: Optional[str] = None, *args, user=None, **kwargs):
        core_alias = alias if alias else cls.__name__
        if user is not None:
            user_name = getattr(user, 'alias', str(user))
            core_alias = f"{user_name}:{core_alias}"
        name = f"{cls.__name__}:{core_alias}:{uuid.uuid4().hex}"
        kwargs.pop('name', None)
        instance = super().__new__(cls, name=name, alias=core_alias, **kwargs)
        # 在 __new__ 中直接设置 name，防止 __init__ 调用 super().__init__(alias=...)
        # 时因未传 name 而被 UniqueObject.__init__ 覆盖
        instance.name = name
        return instance

    def __init__(
        self, products: Sequence["Product"], alias: Optional[str] = None,
        start_dt: Optional["DataTime"] = None, end_dt: Optional["DataTime"] = None,
        user: Optional["Principal"] = None,
    ):
        if not hasattr(self, '_initialized'):
            super().__init__(name=self.name, alias=alias)
            self.state = FactorTesterState(
                products, alias=alias, start_dt=start_dt, end_dt=end_dt,
                user=user,
            )

    # Factor evaluation routes use these operations to store Alpha outputs and
    # imported precomputed artifacts in this run's result cache.
    def _get_result(self, factor: Any) -> Any:
        from tools.factors.FactorRunResult import FactorRunResult
        with self.state._results_lock:
            if factor not in self.state.results:
                self.state.results[factor] = FactorRunResult(factor=factor)
            return self.state.results[factor]

    def discard_result(self, factor: Any, *, clear_factor: bool = True) -> None:
        with self.state._results_lock:
            result = self.state.results.pop(factor, None)
        if result is not None:
            result.clear_caches()
        if clear_factor:
            factor.clear()

    def calc_factor(
        self, factors: Any, warmup_window: Any = None, intermediates=(),
    ) -> None:
        from collections import defaultdict

        from tools.data.types import DataFreq
        from tools.factors.Factors import Factor
        from tools.factors.PrecomputedFactorArtifact import PrecomputedFactorArtifact
        from tools.factors.evaluation import evaluate_factors
        from tools.factors.evaluation.source_frequency import resolve_source_frequency

        if isinstance(factors, Factor):
            factors = [factors]
        else:
            factors = list(factors)
        self.state.factors = factors

        compatible: dict[DataFreq, list[Factor]] = defaultdict(list)
        artifacts: list[PrecomputedFactorArtifact] = []
        for factor in factors:
            if isinstance(factor, Factor):
                freq = resolve_source_frequency(factor, self.state.products)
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
                batch, products=self.state.products, freq=freq,
                start_dt=self.state.start_dt, end_dt=self.state.end_dt,
                warmup_window=warmup_window,
                **({"intermediates": intermediates} if intermediates else {}),
            )

        for artifact in artifacts:
            artifact.evaluate(
                self.state.products,
                start_dt=self.state.start_dt,
                end_dt=self.state.end_dt,
            )
