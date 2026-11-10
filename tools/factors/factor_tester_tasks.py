"""Task handlers dispatched by FactorTester.dispatch(task_name, **kwargs).

Each function here is the exact logic that used to live as a FactorTester
method body -- moved out, with `self` renamed to `state: FactorTesterState`,
so FactorTester itself can be a thin dispatcher with no business logic of
its own. Behavior is unchanged from the pre-refactor methods.
"""

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any, Callable, List, Optional, Set

import pandas as pd

from tools.data.types import DataColumn

if TYPE_CHECKING:
    from tools.data.types import DataTime
    from tools.factors.Factors import Factor
    from tools.factors.factor_tester_state import FactorTesterState
    from tools.factors.FactorRunResult import FactorRunResult
    from tools.products.Product import Product


def delete(state: "FactorTesterState") -> None:
    from tools.parameters.Parameter import Parameter  # noqa: F401  (kept for parity with prior import-time side effects)
    for f in list(state.factors):
        try:
            if f.family is not None:
                for param in list(f.family.params):
                    if not param.alias.startswith('$'):
                        try:
                            param.delete()
                        except Exception:
                            pass
            f.clear()
            f.delete()
        except Exception:
            pass
    with state._results_lock:
        for result in state.results.values():
            result.clear_caches()
        state.results.clear()
    state.factors.clear()
    state.products = set()
    state.all_products = set()
    try:
        state.logger.info("factor_tester_deleted", extra={"tester_alias": state.alias})
    except Exception:
        pass


def get_result(state: "FactorTesterState", factor: "Factor") -> "FactorRunResult":
    from tools.factors.FactorRunResult import FactorRunResult
    with state._results_lock:
        if factor not in state.results:
            state.results[factor] = FactorRunResult(factor=factor)
        return state.results[factor]


def discard_result(state: "FactorTesterState", factor: "Factor", *, clear_factor: bool = True) -> None:
    with state._results_lock:
        result = state.results.pop(factor, None)
    if result is not None:
        result.clear_caches()
    if state.last_group_factor is factor:
        state.last_group_factor = None
    if clear_factor:
        factor.clear()


def update_time_range(state: "FactorTesterState", start_dt: "DataTime", end_dt: "DataTime") -> None:
    state.start_dt = start_dt
    state.end_dt = end_dt
    state.start_date = start_dt.ts
    state.end_date = end_dt.ts
    state.logger.info(f"Time range updated to {start_dt} - {end_dt}")


def sift_product(state: "FactorTesterState", sift_func: Callable[["Product"], bool]) -> None:
    new_products = set()
    for product in state.products:
        if sift_func(product):
            new_products.add(product)
    state.products = new_products


def sift_product_by_empty_data(state: "FactorTesterState") -> None:
    new_products = set()
    for product in state.products:
        df = product.get_some_data(copy=False)
        if not df.empty and max(df[DataColumn.VOLUME.name]) > 0:
            new_products.add(product)
    state.products = new_products
    state.sift_product_by_empty_data_bool = True


def sift_product_by_volumes(
    state: "FactorTesterState", ratio: Optional[float] = None,
    time_col: Optional[Any] = None, time_range: Optional[Any] = None,
) -> Set["Product"]:
    if ratio is None:
        return state.products
    if not state.sift_product_by_empty_data_bool:
        sift_product_by_empty_data(state)
    results = {}
    for product in state.products:
        sum_volume = product.get_slices(
            target_cols=DataColumn.VOLUME, time_col=time_col, time_range=time_range, copy=False,
        ).sum().values
        if sum_volume == 0:
            continue
        results[product] = sum_volume
    sorted_products = sorted(results, key=lambda x: results[x], reverse=True)
    return set(sorted_products[:int(len(sorted_products) * ratio)])


def calc_factor(
    state: "FactorTesterState", factors: "Factor|List[Factor]",
    warmup_window: pd.Timedelta | None = None, intermediates=(),
) -> None:
    from tools.factors.Factors import Factor
    from tools.factors.PrecomputedFactorArtifact import PrecomputedFactorArtifact
    from tools.factors.evaluation import evaluate_factors
    from tools.factors.evaluation.source_frequency import resolve_source_frequency

    if isinstance(factors, Factor):
        factors = [factors]
    else:
        factors = list(factors)
    state.factors = factors

    # Every expression factor uses the same Alpha batch boundary, including a
    # one-root batch. Resolve the source frequency with Factor.evaluate's
    # canonical policy before partitioning; this also prevents factors that
    # rely on automatic frequency inference from falling into per-factor work.
    from tools.data.types import DataFreq
    compatible: dict[DataFreq, list["Factor"]] = defaultdict(list)
    artifacts: list[PrecomputedFactorArtifact] = []
    for factor in factors:
        if isinstance(factor, Factor):
            freq = resolve_source_frequency(factor, state.products)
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
            batch, products=state.products, freq=freq,
            start_dt=state.start_dt, end_dt=state.end_dt,
            warmup_window=warmup_window,
            **({"intermediates": intermediates} if intermediates else {}),
        )

    # Imported data is not an expression plan and intentionally bypasses the
    # Alpha evaluator. Its type and frozen provenance are checked at import.
    for artifact in artifacts:
        artifact.evaluate(
            state.products, start_dt=state.start_dt, end_dt=state.end_dt,
        )


def ic_stats(state: "FactorTesterState", ic_series: pd.Series) -> pd.Series:
    from tools.factors.tester_calc.single_factor_test.ic import ic_stats as _ic_stats
    return _ic_stats(ic_series)


def resolve_factor(state: "FactorTesterState", factor_alias: str) -> Optional["Factor"]:
    return next(
        (f for f in state.factors if f.alias == factor_alias or f.name == factor_alias),
        None,
    )
