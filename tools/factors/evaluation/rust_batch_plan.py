"""Compile FactorExpr into a shared Rust time × product DAG.

Python supplies source arrays and labelled timeline metadata. Sampling, causal
as-of carry, arithmetic, temporal searches and matrix kernels execute in Rust.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from tools.data.types import DataColumnRef, DataFreq, finest_index
from alpha.factor import (
    POINTWISE_OPS, CompositeExpr as AlphaCompositeExpr,
    ConstExpr as AlphaConstExpr, ContinuousAdjustmentExpr,
    MatchValueRef, RollingOp as AlphaRollingOp,
    RollingPairOp as AlphaRollingPairOp, ShiftOp as AlphaShiftOp,
    WhereOp as AlphaWhereOp,
)
from alpha.factor.term import TermStructureExpr as AlphaTermStructureExpr, term_plan_fields
from alpha.factor import BarSinceExpr as AlphaBarSinceExpr, MatchBarDistanceExpr as AlphaMatchBarDistanceExpr
from alpha.factor.scope import GroupByScopeOp as AlphaGroupByScopeOp
from alpha.factor.plan import RollingDynamicOp as AlphaRollingDynamicOp
from alpha.factor.plan import SessionRollingOp as AlphaSessionRollingOp
from alpha.factor.plan import ProductShiftOp as AlphaProductShiftOp
from alpha.factor.plan import RollingTruncateOp as AlphaRollingTruncateOp
from alpha.factor.plan import ProductValueOp as AlphaProductValueOp
from alpha.factor.plan import IntervalBarsOp as AlphaIntervalBarsOp
from tools.factors.adapters.conditional import WhereOp as HostWhereOp
from tools.factors.adapters.composite import CompositeExprAdapter
from tools.factors.expr.core import EvaluateContext, FactorExpr
from tools.factors.expr.leaf import ColumnRef, ConstExpr, CategoryBoolRef
from tools.factors.adapters.rolling_windows import WindowBarsExpr, IntervalBarsExpr, _resolve_windows
from tools.factors.adapters.host_rolling_op import HostRollingOp
from tools.factors.adapters.shift import ShiftOp as HostShiftOp
from tools.factors.adapters.groupby_scope import GroupByScopeOp
from tools.factors.adapters.cross_sectional import CrossSectionalExprAdapter
from tools.factors.adapters.bar_search import ScopeLengthDefault
from tools.factors.adapters.lookback_scope import BarCountScope, TradingDayScope, SessionScope
from tools.factors.adapters.signal_align import SignalAlign
from tools.factors.evaluation.signal_alignment import _index_level_freqs, _named_time_index


@dataclass(eq=False)
class _Grid:
    id: int
    index: pd.Index
    positions: np.ndarray
    times: np.ndarray


@dataclass
class _Ref:
    id: int
    grid: _Grid
    signal: DataFreq | None = None
    scalar: bool = False
    columns: tuple = ()


def _times(index: pd.Index) -> np.ndarray:
    values = finest_index(index) if isinstance(index, pd.MultiIndex) else index
    if isinstance(values, pd.DatetimeIndex):
        return np.ascontiguousarray(values.as_unit('ns').asi8)
    return np.arange(len(index), dtype=np.int64)


def _trading_days_for_index(index: pd.Index) -> pd.DatetimeIndex:
    if isinstance(index, pd.MultiIndex):
        level = next(
            (
                position for position, name in enumerate(index.names)
                if name and str(name).upper().startswith("DAY")
            ),
            0,
        )
        timestamps = pd.to_datetime(index.get_level_values(level))
    else:
        timestamps = pd.to_datetime(index)
    days = pd.DatetimeIndex(timestamps)
    if days.tz is not None:
        days = days.tz_localize(None)
    return days.normalize()


def _term_source_index(product: Any, freq: Any, preloaded: dict | None) -> pd.Index:
    if preloaded is not None:
        data = preloaded.get((product, getattr(freq, "name", freq)))
        if data is None:
            data = preloaded.get(product)
        if data is not None:
            return data.index
    try:
        data = product.get_some_data(freq, copy=False)
    except Exception:
        return pd.Index([])
    if data is None or data.empty:
        return pd.Index([])
    return data.index


def _walk(expressions):
    seen = set()
    def visit(expr):
        key = expr._structural_key()
        if key in seen:
            return
        seen.add(key)
        yield expr
        if not isinstance(expr, AlphaTermStructureExpr):
            for operand in getattr(expr, '_operands', ()):
                yield from visit(operand)
    for expression in expressions:
        yield from visit(expression)


class _PlanBuilder:
    def __init__(self, ctx: EvaluateContext, expressions: list[FactorExpr]):
        from alpha import BatchPlan
        self.ctx = ctx
        self.plan = BatchPlan()
        self.inputs: list[np.ndarray] = []
        self.memo: dict[tuple, _Ref] = {}
        self.aligned: dict[tuple, _Ref] = {}
        self.products = tuple(ctx.products)
        self.frames = {}

        def collect_input_frames(expr):
            key = expr._structural_key()
            if key in self.frames:
                return
            if isinstance(expr, ContinuousAdjustmentExpr):
                if _matches_precomputed_adjustment(expr, ctx):
                    collect_input_frames(expr.bundle_adjusted_data)
                return
            if isinstance(expr, ColumnRef):
                self.frames[key] = expr._evaluate(ctx)
                return
            if (getattr(expr, '_rust_frame_input', False)
                    and isinstance(getattr(expr, 'frame', None), pd.DataFrame)
                    and not getattr(expr, '_operands', ())):
                self.frames[key] = expr.frame
                return
            if not isinstance(expr, AlphaTermStructureExpr):
                for operand in getattr(expr, '_operands', ()):
                    collect_input_frames(operand)

        for expression in expressions:
            collect_input_frames(expression)
        term_nodes = [
            node
            for expression in expressions
            for node in _walk([expression])
            if isinstance(node, AlphaTermStructureExpr)
        ]
        self._term_source_indexes = {}
        if not self.frames and not ctx.preloaded and ctx.panel_timeline is None and term_nodes:
            for product in self.products:
                source_index = _term_source_index(product, ctx.freq, ctx.preloaded)
                if len(source_index):
                    self._term_source_indexes[product] = source_index
        if ctx.panel_timeline is not None:
            index = ctx.panel_timeline.index
        elif self.frames:
            index = next(iter(self.frames.values())).index
        elif ctx.preloaded:
            index = next(iter(ctx.preloaded.values())).index
            for product in self.products:
                frame = ctx.preloaded.get((product, ctx.freq.name))
                if frame is not None:
                    index = index.union(frame.index, sort=False)
        elif self._term_source_indexes:
            index = next(iter(self._term_source_indexes.values()))
            for source_index in self._term_source_indexes.values():
                if not index.equals(source_index):
                    index = index.union(source_index, sort=False)
        else:
            raise ValueError('a Rust panel plan requires a concrete source timeline')
        for frame in self.frames.values():
            if not index.equals(frame.index):
                index = index.union(frame.index, sort=False)
        if isinstance(index, pd.MultiIndex):
            order = np.argsort(_times(index), kind='stable')
            index = index.take(order)
        elif isinstance(index, pd.DatetimeIndex):
            index = index.sort_values()
        self.index = index
        if (ctx.panel_timeline is not None
                and hasattr(ctx.panel_timeline, 'observed')
                and ctx.panel_timeline.index.equals(index)
                and ctx.panel_timeline.products == self.products):
            self.observed = ctx.panel_timeline.observed
            self.days = ctx.panel_timeline.days
        elif ctx.panel_timeline is not None:
            self.observed = ctx.panel_timeline.observed_mask.reindex(
                index=index, columns=self.products, fill_value=False,
            ).to_numpy(dtype=np.uint8).T
            day_values = pd.Series(np.asarray(ctx.panel_timeline.trading_days),
                                   index=ctx.panel_timeline.index).reindex(index)
            self.days = pd.factorize(day_values, sort=False)[0].astype(np.int64)
        else:
            self.observed = np.ones((len(self.products), len(index)), dtype=np.uint8)
            if self._term_source_indexes:
                self.observed = np.zeros((len(self.products), len(index)), dtype=np.uint8)
                for g, product in enumerate(self.products):
                    source_index = self._term_source_indexes.get(product)
                    if source_index is not None:
                        self.observed[g] = index.isin(source_index)
            elif ctx.preloaded:
                for g, product in enumerate(self.products):
                    frame = ctx.preloaded.get((product, ctx.freq.name))
                    if frame is None:
                        frame = ctx.preloaded.get(product)
                    if frame is not None:
                        self.observed[g] = index.isin(frame.index)
            day_values = index.get_level_values(0) if isinstance(index, pd.MultiIndex) else index
            if isinstance(day_values, pd.DatetimeIndex):
                day_values = day_values.normalize()
            self.days = pd.factorize(day_values, sort=False)[0].astype(np.int64)
        self.base = self.grid(index, np.arange(len(index), dtype=np.int64))
        self._session_calendar_indices = None

    def session_calendar_indices(self):
        """Freeze one compact session calendar for every node in the plan."""
        if self._session_calendar_indices is None:
            timeline = self.ctx.panel_timeline
            if timeline is None or not timeline.index.equals(self.index):
                raise ValueError('session rolling requires a timeline matching the source grid')
            days = np.asarray(self.days)
            if not len(days) or np.any(days < 0):
                raise ValueError('session rolling requires trading-day labels')
            starts = np.r_[0, np.flatnonzero(days[1:] != days[:-1]) + 1]
            ends = np.r_[starts[1:], len(days)]
            if len(np.unique(days[starts])) != len(starts):
                raise ValueError('session rolling requires contiguous trading-day labels')
            times = timeline.times_ns
            indices = [len(starts)]
            for start, end in zip(starts, ends):
                indices.extend([int(times[start]), int(times[end - 1]), int(end - start)])
            self._session_calendar_indices = indices
        return self._session_calendar_indices

    def input(self, values) -> int:
        self.inputs.append(np.ascontiguousarray(values, dtype=float).reshape(-1))
        return len(self.inputs) - 1

    def grid(self, index, positions) -> _Grid:
        times = _times(index)
        grid_id = self.plan.grid(times, np.ascontiguousarray(self.days[positions]),
                                 np.ascontiguousarray(self.observed[:, positions]).reshape(-1))
        return _Grid(grid_id, index, positions, times)

    def add(self, op, children=(), params=(), indices=(), *, grid=None,
            signal=None, scalar=False, columns=None):
        grid = self.base if grid is None else grid
        node = self.plan.add(op, [child.id for child in children], list(params),
                             list(indices), grid.id)
        return _Ref(node, grid, signal, scalar,
                    self.products if columns is None else tuple(columns))

    def align(self, ref: _Ref, grid: _Grid) -> _Ref:
        if ref.scalar or ref.grid is grid:
            return ref
        key = (ref.id, grid.id)
        if key not in self.aligned:
            if ref.signal is not None:
                mapping = self.plan.asof_indices(ref.grid.times, grid.times)
            else:
                mapping = ref.grid.index.get_indexer(grid.index)
            self.aligned[key] = self.add('reindex', [ref], indices=mapping,
                                        grid=grid, columns=ref.columns)
        return self.aligned[key]

    def common(self, refs):
        non_scalar = [ref for ref in refs if not ref.scalar]
        if not non_scalar:
            return self.base, None
        raw = [ref for ref in non_scalar if ref.signal is None]
        if raw:
            return raw[0].grid, None
        # Equal frequency follows the right operand, as in pointwise alignment.
        chosen = min(reversed(non_scalar), key=lambda ref: ref.signal.value)
        return chosen.grid, chosen.signal

    def point(self, op, refs):
        grid, signal = self.common(refs)
        columns = max(refs, key=lambda ref: len(ref.columns) if not ref.scalar else 0).columns
        return self.add(op, [self.align(ref, grid) for ref in refs], grid=grid,
                        signal=signal, scalar=all(ref.scalar for ref in refs), columns=columns)

    def select_product_lanes(self, value, selected_products, fallback, *, grid, signal=None):
        selected = set(selected_products)
        condition = self.add(
            'product',
            params=[float(product in selected) for product in self.products],
            grid=grid,
        )
        return self.add(
            'where', [condition, value, fallback], grid=grid,
            signal=signal, columns=value.columns,
        )

    def rolling_by_product_window(self, expr, children, truncation_refs, product_periods,
                                  *, grid, signal):
        """Compile heterogeneous bar windows as Rust lane plans.

        Product metadata resolves a duration to one of a small number of bar
        counts. Keep all arithmetic in the Rust PanelPlan: each unique count
        gets a native rolling node and a product-lane mask selects its result.
        """
        if expr._n_data != 1:
            raise ValueError('heterogeneous rolling windows require a unary operator')
        if truncation_refs:
            raise ValueError('heterogeneous rolling windows do not support dynamic truncation')

        fallback = self.add('const', params=[float('nan')], scalar=True, columns=(), grid=grid)
        result = fallback
        groups = {}
        for product, count in product_periods.items():
            groups.setdefault(int(count), []).append(product)
        for count, products in sorted(groups.items()):
            if count <= 0:
                raise ValueError('rolling window must resolve to a positive bar count')
            minimum = expr._min_periods_value(count)
            quantile = expr.quantile
            params = [0, count, 0, minimum,
                      float(expr.nan_policy.value == 'propagate'),
                      0.5 if quantile is None else float(quantile), -1.0, -1.0]
            rolling = self.add(
                'rolling:' + expr.op.removeprefix('rolling_'), children, params,
                grid=grid, signal=signal, columns=children[0].columns,
            )
            result = self.select_product_lanes(
                rolling, products, result, grid=grid, signal=signal,
            )
        return result

    def scope(self, scope):
        if isinstance(scope, BarCountScope):
            return 1, scope.resolved_count(ctx=self.ctx), 0
        if isinstance(scope, TradingDayScope):
            if self.ctx.panel_timeline is None:
                raise ValueError('trading_day scope requires panel_timeline')
            return 2, 0, 0
        if isinstance(scope, SessionScope):
            return 3, 0, int(pd.Timedelta(scope.gap).value)
        raise TypeError(f'unsupported scope {scope!r}')

    def match_predicate(self,expr,grid,dependencies):
        if isinstance(expr,MatchValueRef):return {'op':expr.kind}
        if isinstance(expr,(ConstExpr,AlphaConstExpr)):
            return {'op':'const','value':None if np.isnan(float(expr.value)) else float(expr.value)}
        if isinstance(expr, (HostWhereOp, AlphaWhereOp)):
            c,a,b=[self.match_predicate(x,grid,dependencies) for x in expr.operands]
            return dict(op='where',condition=c,when_true=a,when_false=b)
        if isinstance(expr, (CompositeExprAdapter, AlphaCompositeExpr)) and expr.op in POINTWISE_OPS:
            args=[self.match_predicate(x,grid,dependencies) for x in expr.operands]
            op={'bimax':'max','bimin':'min'}.get(expr.op,expr.op)
            if len(args)==1:return dict(op='unary',kind=op,a=args[0])
            result=args[0]
            for child in args[1:]:result=dict(op='binary',kind=op,a=result,b=child)
            return result
        child=self.align(self.build(expr),grid)
        if all(child.id!=old.id for old in dependencies):dependencies.append(child)
        return dict(op='input',index=next(i for i,x in enumerate(dependencies) if x.id==child.id))

    def search(self,expr):
        import json
        is_match=isinstance(expr,AlphaMatchBarDistanceExpr)
        child=self.build(expr.value if is_match else expr.condition)
        if child.signal is not None:child=self.align(child,self.base)
        dependencies=[]
        predicate=self.match_predicate(expr.condition,child.grid,dependencies) if is_match else None
        refs=[child,*dependencies]
        nodes=[dict(kind='column',index=i) for i in range(len(refs))]
        partition=expr.scope.resolved_count(ctx=self.ctx) if isinstance(expr.scope,BarCountScope) else None
        lookback=BarCountScope(expr.lookback).resolved_count(ctx=self.ctx) if expr.lookback is not None else None
        day=isinstance(expr.scope,TradingDayScope)
        if day and self.ctx.panel_timeline is None:raise ValueError('trading_day search requires frozen panel_timeline')
        boundary=None
        if day:boundary=len(nodes);nodes.append(dict(kind='boundary',index=0))
        default=expr.operands[-1];dynamic=isinstance(default,ScopeLengthDefault)
        value=0.0 if dynamic else float(default.value)
        nodes.append(dict(kind='search',child=0,dependencies=list(range(1,len(refs))),boundary=boundary,
            predicate=predicate,partition=partition,lookback=lookback,
            gap_ns=int(pd.Timedelta(expr.scope.gap).value) if isinstance(expr.scope,SessionScope) else None,
            nearest=expr.select=='nearest',default_scope=dynamic,default=None if np.isnan(value) else value,
            include_current=getattr(expr,'include_current',False),propagate_nan=expr.nan_policy.value=='propagate'))
        index=self.plan.add_kernel(json.dumps(dict(nodes=nodes,outputs=[len(nodes)-1]),allow_nan=False),
            [r.id for r in refs],child.grid.id,len(self.products),day)
        return _Ref(index,child.grid,child.signal,False,child.columns)

    def signal(self, expr):
        child = self.build(expr.operands[0])
        if child.signal is not None:
            child = self.align(child, self.base)
        source = child.grid
        freq = DataFreq(expr.signal_freq)
        levels = _index_level_freqs(source.index, target_freq=freq)
        template, names = _named_time_index(pd.DataFrame(index=source.index), levels)
        level = next((item for item in levels if freq.value % item.freq.value == pd.Timedelta(0)), None)
        if level is None:
            raise ValueError(f'frequency {freq} is not an integer multiple of an input frequency')
        multiple = int(freq.value / level.freq.value)
        keys = pd.DatetimeIndex(template.index.get_level_values(level.pos)).as_unit('ns').asi8
        bp, mask = expr.basepoint, []
        if freq.is_day_multiple() and expr.daily_basepoint is not None:
            mask = list(pd.DatetimeIndex(finest_index(source.index)).time == pd.Timestamp(expr.daily_basepoint).time())
            bp = 'mask'
        elif callable(bp):
            selection = bp(template.groupby(names[level.pos]))
            if not isinstance(selection, pd.Series) or selection.dtype != bool:
                raise TypeError('basepoint function must return a boolean Series')
            mask, bp = selection.to_list(), 'mask'
        gap = int(pd.Timedelta(expr.end_session_gap).value) if expr.end_session_skip and not freq.is_day_multiple() else None
        positions = np.asarray(self.plan.signal_indices(np.ascontiguousarray(keys), source.times,
                                                       multiple, bp, mask, gap), dtype=np.int64)
        keep = [i for i, name in enumerate(names) if not str(name).startswith('_SIGNAL@')]
        arrays = [template.index.get_level_values(i).take(positions) for i in keep]
        new_names = [f'_SIGNAL@{freq.name}' if i == level.pos else str(names[i]).split('@')[-1] for i in keep]
        index = pd.MultiIndex.from_arrays(arrays, names=new_names)
        grid = self.grid(index, source.positions[positions])
        return self.add('reindex', [child], indices=positions, grid=grid,
                        signal=freq, columns=child.columns)

    def term(self, expr):
        from tools.products.AdjustableTermStructure import TERM_DAYS_TO_MATURITY_COL, TERM_RANK_COL
        fields = term_plan_fields(expr)
        if fields is None:
            return None
        near, far, depth, column = fields
        if min(near, far, depth) < 0:
            raise ValueError('term ranks and depth must be nonnegative')
        slots = max(near, far, depth, 1) + 1
        mapping = np.full((len(self.products), len(self.index)), -1.0)
        raw_values, raw_days, lengths = [], [], []
        trading_days = _trading_days_for_index(self.index)
        needs_days = expr.op in {'term_carry_annualized', 'term_slope_segment', 'term_slope', 'term_curvature'}
        for g, product in enumerate(self.products):
            supports = getattr(product, 'supports_term_structure', None)
            if callable(supports) and not supports():
                continue
            if not hasattr(product, 'get_term_structure'):
                continue
            days = trading_days[self.observed[g].astype(bool)].unique()
            batch = getattr(product, 'get_term_structures', None)
            curves = batch(days, depth=slots) if callable(batch) else {day: product.get_term_structure(day, depth=slots) for day in days}
            by_day = {}
            for day in days:
                curve = curves.get(pd.Timestamp(day).normalize(), pd.DataFrame())
                if not isinstance(curve, pd.DataFrame):
                    curve = pd.DataFrame(curve)
                if not curve.empty and TERM_RANK_COL in curve:
                    curve = curve.sort_values(TERM_RANK_COL, kind='stable')
                if not curve.empty and column not in curve:
                    raise KeyError(f'{column!r} not in term curve')
                if not curve.empty and needs_days and TERM_DAYS_TO_MATURITY_COL not in curve:
                    raise KeyError(f'{TERM_DAYS_TO_MATURITY_COL!r} not in term curve')
                count = min(len(curve), slots)
                values, maturity = np.full(slots, np.nan), np.full(slots, np.nan)
                if count:
                    values[:count] = curve[column].to_numpy(dtype=float)[:count]
                    if TERM_DAYS_TO_MATURITY_COL in curve:
                        maturity[:count] = curve[TERM_DAYS_TO_MATURITY_COL].to_numpy(dtype=float)[:count]
                by_day[day] = len(lengths)
                lengths.append(count)
                raw_values.append(values)
                raw_days.append(maturity)
            mapping[g] = [by_day.get(day, -1) if self.observed[g, i] else -1 for i, day in enumerate(trading_days)]
        ops = ['term_spread', 'term_ratio', 'term_log_ratio', 'term_contango',
               'term_carry_annualized', 'term_slope_segment', 'term_rank_value',
               'term_slope', 'term_curvature']
        inputs = [self.input(raw_values), self.input(raw_days), self.input(lengths), self.input(mapping), slots]
        return self.add('term', params=[near, far, depth, ops.index(expr.op)], indices=inputs)

    def build(self, expr) -> _Ref:
        key = expr._structural_key()
        if key in self.memo:
            return self.memo[key]
        if isinstance(expr, ContinuousAdjustmentExpr):
            if not _matches_precomputed_adjustment(expr, self.ctx):
                raise TypeError(
                    "the historical matrix planner cannot execute Alpha adjustment; "
                    "use the Alpha/Nautilus plan or an exact precomputed backtest column"
                )
            result = self.build(expr.bundle_adjusted_data)
        elif isinstance(expr, ColumnRef):
            frame = self.frames[key].reindex(index=self.index, columns=self.products)
            result = self.add('column', params=[self.input(frame.to_numpy(dtype=float).T)])
        elif isinstance(expr, (ConstExpr, AlphaConstExpr)):
            result = self.add('const', params=[float(expr.value)], scalar=True, columns=())
        elif isinstance(expr, WindowBarsExpr):
            if not isinstance(expr.window, ConstExpr):
                raise ValueError('window_bars requires a resolved window')
            common, count, _ = _resolve_windows(expr.window.value, self.ctx.freq, self.products)
            if not common:
                raise ValueError('window_bars cannot resolve a scalar bar count across products')
            result = self.add('product', params=[float(count)] * len(self.products))
        elif isinstance(expr, IntervalBarsExpr):
            source_index = finest_index(self.index) if isinstance(self.index, pd.MultiIndex) else self.index
            if not isinstance(source_index, pd.DatetimeIndex):
                raise ValueError('interval_bars requires source timestamps')
            result = self.add('bar_count', indices=[expr.start_ns, expr.end_ns])
        elif isinstance(expr, CategoryBoolRef):
            values = [float(expr.category.is_in_category(expr.category_name, p)) for p in self.products]
            result = self.add('product', params=values)
        elif isinstance(expr, SignalAlign):
            result = self.signal(expr)
        elif isinstance(expr, AlphaTermStructureExpr):
            result = self.term(expr)
        elif isinstance(expr,(AlphaBarSinceExpr,AlphaMatchBarDistanceExpr)):
            result=self.search(expr)
        elif isinstance(expr, (HostRollingOp, GroupByScopeOp)):
            children = [self.build(c) for c in expr.operands[expr._data_start:expr._data_start + expr._n_data]]
            dynamic_truncation = isinstance(expr, HostRollingOp) and any(
                boundary is not None and not (
                    isinstance(boundary, ConstExpr)
                    and isinstance(boundary.value, int)
                    and not isinstance(boundary.value, bool)
                )
                for boundary in (expr.trunc_start, expr.trunc_end)
            )
            truncation_refs = []
            if dynamic_truncation:
                truncation_refs = [
                    self.build(boundary)
                    for boundary in (expr.trunc_start, expr.trunc_end)
                    if boundary is not None and not (
                        isinstance(boundary, ConstExpr)
                        and isinstance(boundary.value, int)
                        and not isinstance(boundary.value, bool)
                    )
                ]
            all_children = [*children, *truncation_refs]
            grid, signal = self.common(all_children)
            all_children = [self.align(c, grid) for c in all_children]
            children = all_children[:len(children)]
            truncation_refs = all_children[len(children):]
            session_window = False
            compiled_window = False
            if isinstance(expr, HostRollingOp):
                timeline = getattr(self.ctx, "panel_timeline", None)
                window = expr.window.window if isinstance(expr.window, WindowBarsExpr) else expr.window
                value = window.value if isinstance(window, ConstExpr) else None
                duration = pd.Timedelta(value) if isinstance(value, (str, pd.Timedelta)) else None
                if (duration is not None and duration >= pd.Timedelta(days=1)
                        and duration % pd.Timedelta(days=1) == pd.Timedelta(0)
                        and timeline is not None):
                    if expr._n_data != 1 or expr.trunc_start is not None or expr.trunc_end is not None:
                        raise ValueError('session rolling does not support multiple inputs or truncation')
                    lookback = int(duration / pd.Timedelta(days=1))
                    indices = self.session_calendar_indices()
                    minimum = expr._min_periods_value(1)
                    params = [lookback, minimum,
                              float(expr.nan_policy.value == 'propagate'),
                              0.5 if expr.quantile is None else float(expr.quantile)]
                    result = self.add(
                        'session_rolling:' + expr.op.removeprefix('rolling_'),
                        children, params, indices, grid=grid, signal=signal,
                        columns=children[0].columns,
                    )
                    session_window = True
                elif (duration is not None and duration >= pd.Timedelta(days=1)
                      and timeline is None and isinstance(expr.window, WindowBarsExpr)):
                    raise TypeError('trading-day rolling requires panel timeline')
            if isinstance(expr, HostRollingOp) and not session_window:
                if not isinstance(expr.window, ConstExpr):
                    if not isinstance(expr.window, WindowBarsExpr) or not isinstance(expr.window.window, ConstExpr):
                        raise TypeError('rolling window must resolve to a constant')
                    window_value = expr.window.window.value
                else:
                    window_value = expr.window.value
                window_products = [product for product in self.products if product in children[0].columns]
                common, count, product_periods = _resolve_windows(
                    window_value, self.ctx.freq, window_products,
                )
                if not common:
                    if isinstance(expr.window, WindowBarsExpr):
                        raise ValueError('window_bars cannot resolve a scalar bar count across products')
                    result = self.rolling_by_product_window(
                        expr, children, truncation_refs, product_periods,
                        grid=grid, signal=signal,
                    )
                    compiled_window = True
                else:
                    scope = (0, count, 0)
                    minimum = expr._min_periods_value(count)
                    quantile = expr.quantile
            elif isinstance(expr, GroupByScopeOp):
                scope = self.scope(expr.scope)
                minimum = expr.min_periods if expr.min_periods is not None else 1
                quantile = expr.quantile_value
                if isinstance(quantile, ConstExpr):
                    quantile = quantile.value
            if not session_window and not compiled_window:
                start = float(expr.trunc_start.value) if isinstance(expr.trunc_start, ConstExpr) else -1.0
                end = float(expr.trunc_end.value) if isinstance(expr.trunc_end, ConstExpr) else -1.0
                params = [*scope, minimum, float(expr.nan_policy.value == 'propagate'),
                          0.5 if quantile is None else float(quantile), start, end]
                if dynamic_truncation:
                    if expr._n_data != 1:
                        raise TypeError('dynamic truncation requires a unary rolling operator')
                    import json

                    column_nodes = [
                        {'kind': 'column', 'index': index}
                        for index in range(1 + len(truncation_refs))
                    ]
                    child_offsets = []
                    ref_index = 1
                    start_offset = end_offset = -1
                    for boundary, slot in ((expr.trunc_start, 0), (expr.trunc_end, 1)):
                        if boundary is None:
                            child_offsets.append(None)
                        elif (
                            isinstance(boundary, ConstExpr)
                            and isinstance(boundary.value, int)
                            and not isinstance(boundary.value, bool)
                        ):
                            if slot == 0:
                                start_offset = int(boundary.value)
                            else:
                                end_offset = int(boundary.value)
                            child_offsets.append(None)
                        else:
                            child_offsets.append(ref_index)
                            ref_index += 1
                    operation = expr.op.removeprefix('rolling_')
                    rolling_node = {
                        'kind': 'rolling', 'child': 0, 'window': int(scope[1]),
                        'op': operation, 'min_periods': int(minimum),
                        'propagate_nan': expr.nan_policy.value == 'propagate',
                        'trunc_start': start_offset, 'trunc_end': end_offset,
                        'trunc_start_child': child_offsets[0],
                        'trunc_end_child': child_offsets[1],
                    }
                    if operation == 'quantile':
                        rolling_node['quantile'] = float(quantile)
                    column_nodes.append(rolling_node)
                    index = self.plan.add_kernel(
                        json.dumps({'nodes': column_nodes, 'outputs': [len(column_nodes) - 1]},
                                   allow_nan=False),
                        [child.id for child in all_children], grid.id,
                        len(self.products),
                    )
                    result = _Ref(index, grid, signal, False, children[0].columns)
                else:
                    result = self.add(('rolling:' if isinstance(expr, HostRollingOp) else 'scope:') + expr.op.removeprefix('rolling_'),
                                      children, params, grid=grid, signal=signal, columns=children[0].columns)
        elif isinstance(expr, CrossSectionalExprAdapter):
            children = [self.build(c) for c in expr.operands]
            grid, signal = self.common(children)
            categories = []
            if expr.category is not None:
                categories = [-1] * len(self.products)
                for label_id, label in enumerate(expr.category.categories):
                    for g, product in enumerate(self.products):
                        if expr.category.is_in_category(label, product):
                            categories[g] = label_id
            priority = {p: i for i, p in enumerate(sorted(self.products, key=str))}
            op = expr.op.removeprefix('cs_')
            if expr.category is not None:
                op = {
                    'rank': 'group_rank', 'group_rank': 'group_rank',
                    'zscore': 'group_zscore', 'group_zscore': 'group_zscore',
                    'demean': 'group_demean', 'group_demean': 'group_demean',
                }.get(op, op)
            result = self.add('cross:' + op,
                              [self.align(c, grid) for c in children], categories,
                              [priority[p] for p in self.products], grid=grid, signal=signal,
                              columns=('IC',) if expr.op in {'cs_corr', 'cs_spearman'} else self.products)
        elif isinstance(expr, (HostShiftOp, AlphaShiftOp)):
            child = self.build(expr.operand)
            period_value = expr.periods.value
            window_products = [product for product in self.products if product in child.columns]
            common, common_periods, product_periods = _resolve_windows(
                period_value, self.ctx.freq, window_products,
                allow_zero=True, allow_negative=True,
            )
            if common and common_periods >= 0:
                result = self.add('shift', [child], [common_periods], grid=child.grid,
                                  signal=child.signal, columns=child.columns)
            else:
                rows = len(child.grid.index)
                width = len(child.columns)
                mapping = np.full((width, rows), -1, dtype=np.int64)
                if width == len(self.products):
                    observed = self.observed[:, child.grid.positions]
                elif common:
                    observed = np.ones((width, rows), dtype=np.uint8)
                else:
                    raise ValueError('product-specific shift requires the full product axis')
                for lane in range(width):
                    product = child.columns[lane]
                    periods = common_periods if common else product_periods[product]
                    source_rows = np.flatnonzero(observed[lane])
                    target_ordinals = np.arange(len(source_rows), dtype=np.int64)
                    source_ordinals = target_ordinals - int(periods)
                    valid = (source_ordinals >= 0) & (source_ordinals < len(source_rows))
                    target_rows = source_rows[valid]
                    mapping[lane, target_rows] = source_rows[source_ordinals[valid]]
                result = self.add(
                    'reindex', [child], indices=mapping.reshape(-1).tolist(),
                    grid=child.grid, signal=child.signal, columns=child.columns,
                )
        elif isinstance(expr, (HostWhereOp, AlphaWhereOp)):
            result = self.point('where', [self.build(c) for c in expr.operands])
        elif type(expr) in {CompositeExprAdapter, AlphaCompositeExpr} and expr.op in POINTWISE_OPS:
            children = [self.build(c) for c in expr.operands]
            op = {'bimax': 'max', 'bimin': 'min'}.get(expr.op, expr.op)
            if len(children) == 1:
                result = self.point(op, children)
            else:
                result = children[0]
                for child in children[1:]:
                    result = self.point(op, [result, child])
        elif key in self.frames and getattr(expr,'_rust_frame_input',False) and not getattr(expr,'_operands',()):
            frame=self.frames[key].reindex(index=self.index,columns=self.products)
            result=self.add('column',params=[self.input(frame.to_numpy(dtype=float).T)])
        else:
            raise TypeError(f'unsupported Rust plan node: {type(expr).__name__}')
        self.memo[key] = result
        return result


def evaluate_rust_plan(expressions: list[FactorExpr], ctx: EvaluateContext) -> list[pd.DataFrame] | None:
    """Execute once for all products and outputs, sharing repeated subgraphs."""
    execution_mode = getattr(ctx, "execution_mode", "backtest")
    if execution_mode in {"paper", "live"}:
        raise RuntimeError(
            f"Rust panel plans are historical batch computations and cannot calculate "
            f"{execution_mode} signals; use the incremental Rust factor runtime"
        )
    if not expressions or any(isinstance(e, (ConstExpr, AlphaConstExpr)) for e in expressions) or (len(expressions)==1 and isinstance(expressions[0],ColumnRef)):
        return None
    from tools.factors.expr.core import (
        _alpha_batch_plan_context, _alpha_batch_plan_eligible,
        _alpha_batch_plan_expression,
    )
    alpha_expressions = [
        _alpha_batch_plan_expression(expression, ctx) for expression in expressions
    ]
    if all(
        expression is not None and _alpha_batch_plan_eligible(expression)
        for expression in alpha_expressions
    ):
        if any(unsupported_plan_nodes(e, ctx) for e in alpha_expressions):
            return None
        from alpha.factor.plan import compile_plan

        planned = compile_plan(
            alpha_expressions, _alpha_batch_plan_context(ctx),
        )
        if planned is not None:
            return planned
        return None
    if any(unsupported_plan_nodes(e, ctx) for e in expressions):
        return None
    builder = _PlanBuilder(ctx, expressions)
    results: list[pd.DataFrame | None] = [None] * len(expressions)
    planned_indices = []
    for index, expression in enumerate(expressions):
        if isinstance(expression, CrossSectionalExprAdapter) and expression.op in {
            "cs_corr", "cs_spearman",
        }:
            left = builder.frames.get(expression.left._structural_key())
            right = builder.frames.get(expression.right._structural_key())
            if (
                left is not None and right is not None
                and (
                    not len(left.columns.intersection(right.columns))
                    or not len(left.index.intersection(right.index))
                )
            ):
                # Preserve the public IC contract for disjoint source panels:
                # the Rust kernel produces per-time NaN for an undefined
                # correlation, while this input has no shared panel to index.
                results[index] = pd.DataFrame(
                    {"IC": pd.Series(dtype=float)}, index=left.index[:0],
                )
                continue
        planned_indices.append(index)
    if planned_indices:
        outputs = [builder.build(expressions[index]) for index in planned_indices]
        arrays = builder.plan.execute_panel(
            builder.inputs, [ref.id for ref in outputs], len(builder.products),
        )
        for index, values, ref in zip(planned_indices, arrays, outputs, strict=True):
            results[index] = pd.DataFrame(
                np.asarray(values).reshape(len(ref.columns), len(ref.grid.index)).T,
                index=ref.grid.index, columns=ref.columns,
            )
    if any(result is None for result in results):
        raise RuntimeError("Rust factor plan did not produce every requested output")
    return [result for result in results if result is not None]


def try_evaluate_rust_plan(expression: FactorExpr, ctx: EvaluateContext) -> pd.DataFrame | None:
    result = evaluate_rust_plan([expression], ctx)
    return None if result is None else result[0]


def plan_identity(expressions: list[FactorExpr]) -> tuple[tuple, ...]:
    return tuple(node._structural_key() for node in _walk(expressions))


def _matches_precomputed_adjustment(
    expression: ContinuousAdjustmentExpr,
    ctx: EvaluateContext | None,
) -> bool:
    """Allow backtests to reuse a Bundle column only for identical semantics."""
    if getattr(ctx, "execution_mode", "backtest") != "backtest":
        return False
    operator = expression.operator.manifest()
    if operator.get("reuse_source_data") is not True:
        return False
    source = expression.bundle_adjusted_data
    if not isinstance(source, ColumnRef) or not isinstance(source.column, DataColumnRef):
        return False
    actual = dict(source.column.adjustment)
    expected = {
        key: value for key, value in operator.items()
        if key != "reuse_source_data"
    }
    required = {"method", "direction", "price_basis", "anchor"}
    known = {
        "state", "method", "direction", "price_basis", "anchor",
        "ratio_numerator", "ratio_denominator", "provenance", "schema_version",
    }
    if (
        actual.get("state") != "adjusted"
        or not required.issubset(expected)
        or set(actual) - known
        or set(expected) - known
        or any(not isinstance(expected.get(key), str) or not expected[key].strip()
               for key in required)
        or any(str(value) != "1" for value in (
            actual.get("schema_version", 1), expected.get("schema_version", 1),
        ))
    ):
        return False
    compared = required | {
        "ratio_numerator", "ratio_denominator", "provenance",
    }
    return all(actual.get(key) == expected.get(key) for key in compared)


_PLAN_SUPPORTED = (ColumnRef, ConstExpr, AlphaConstExpr, HostRollingOp, AlphaRollingOp, AlphaRollingPairOp, AlphaRollingDynamicOp, AlphaSessionRollingOp, AlphaProductShiftOp, AlphaRollingTruncateOp, AlphaProductValueOp, AlphaIntervalBarsOp, WindowBarsExpr, IntervalBarsExpr, CompositeExprAdapter, AlphaCompositeExpr, HostWhereOp, AlphaWhereOp, HostShiftOp, AlphaShiftOp,
                   GroupByScopeOp, AlphaGroupByScopeOp, AlphaBarSinceExpr, AlphaMatchBarDistanceExpr, CrossSectionalExprAdapter,
                   SignalAlign, CategoryBoolRef, MatchValueRef, ScopeLengthDefault,
                   AlphaTermStructureExpr)


def unsupported_plan_nodes(
    expression: FactorExpr,
    ctx: EvaluateContext | None = None,
) -> tuple[str, ...]:
    unsupported = []
    source = getattr(ctx, 'source', None)

    def plan_nodes(root):
        seen = set()

        def visit(node):
            key = node._structural_key()
            if key in seen:
                return
            seen.add(key)
            yield node
            # This compatibility planner only reuses an exact stored column.
            # Alpha/Nautilus owns operator execution; do not traverse into
            # ratio inputs and accidentally evaluate them in a Python adapter.
            if (isinstance(node, ContinuousAdjustmentExpr)
                    and not _matches_precomputed_adjustment(node, ctx)):
                return
            if isinstance(node, AlphaTermStructureExpr):
                return
            for operand in getattr(node, '_operands', ()):
                yield from visit(operand)

        yield from visit(root)

    for node in plan_nodes(expression):
        if isinstance(node, ContinuousAdjustmentExpr):
            if not _matches_precomputed_adjustment(node, ctx):
                if getattr(ctx, "execution_mode", "backtest") in {"paper", "live"}:
                    unsupported.append(
                        "precomputed adjusted Bundle columns are backtest-only; "
                        "paper/live execution uses the Alpha/Nautilus native stream"
                    )
                else:
                    unsupported.append(
                        "historical matrix planner cannot execute Alpha adjustment; "
                        "use the Alpha/Nautilus plan or an exact precomputed backtest column"
                    )
        elif isinstance(node, ColumnRef) and isinstance(node.column, DataColumnRef):
            if not callable(getattr(source, 'resolve_data_column_ref', None)):
                unsupported.append("source-bound Bundle DataColumnRef")
        elif (not isinstance(node, _PLAN_SUPPORTED)
              and not (isinstance(getattr(node, "frame", None), pd.DataFrame)
                       and not getattr(node, "_operands", ()))):
            unsupported.append(type(node).__name__)
    return tuple(dict.fromkeys(unsupported))
