"""Benchmarks for long-window extrema and bounded batch arg-extrema memory."""

from __future__ import annotations

import platform
import statistics
import sys
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tests.factors._scope_extrema_oracle import _prefix_arg_extreme_loop


def _measure(function: Callable[[], np.ndarray], repeats: int = 3) -> float:
    timings = []
    for _ in range(repeats):
        started = time.perf_counter()
        function()
        timings.append(time.perf_counter() - started)
    return statistics.median(timings)


def _alpha_minmax(rows: np.ndarray, operation: str, window: int) -> np.ndarray:
    from alpha import interval_rolling

    empty = np.empty(0, dtype=np.uint64)
    return np.column_stack([
        interval_rolling(
            rows[:, column], empty, empty, operation, None,
            window, 1, False,
        )
        for column in range(rows.shape[1])
    ])


def _benchmark_alpha_minmax(rng: np.random.Generator) -> None:
    rows, width, window = 2_500, 32, 4_096
    values = rng.normal(size=(rows, width))
    values[::97, 0] = np.nan
    values[::131, 1] = np.inf
    print(f"long live extrema shape={rows}x{width}, W={window}")
    for operation in ("min", "max"):
        native = _alpha_minmax(values, operation, window)
        if native.shape != values.shape:
            raise AssertionError(f"unexpected Alpha output shape {native.shape}")
        elapsed = _measure(
            lambda operation=operation: _alpha_minmax(values, operation, window),
        )
        print(
            f"Alpha Rust rolling_{operation} shape={rows}x{width}, W={window}; "
            f"elapsed={elapsed:7.4f}s"
        )


def _benchmark_alpha_arg_extrema(rng: np.random.Generator) -> None:
    from alpha import interval_rolling

    rows, width, window = 12_000, 8, 255
    values = rng.normal(size=(rows, width))
    values[::113, 0] = np.nan
    values[::157, 1] = np.inf
    empty = np.empty(0, dtype=np.uint64)

    def run() -> np.ndarray:
        return np.column_stack([
            interval_rolling(
                values[:, column], empty, empty, "argmax", None,
                window, window, False,
            )
            for column in range(width)
        ])

    expected = run()
    np.testing.assert_allclose(run(), expected, equal_nan=True)
    elapsed = _measure(run)
    print(
        f"Alpha Rust rolling argmax shape={rows}x{width}, W={window}; "
        f"elapsed={elapsed:7.4f}s"
    )


def _legacy_truncated_arg_extreme(
    values: np.ndarray,
    operation: str,
    start: int,
    end: int,
) -> np.ndarray:
    output = np.full(len(values), np.nan)
    best_index = -1
    for position in range(start, len(values)):
        limit = min(position, end)
        if position == start:
            best_index = start
        elif limit > best_index:
            candidates = values[best_index + 1:limit + 1]
            valid = np.flatnonzero(~np.isnan(candidates))
            if valid.size:
                observed = candidates[valid]
                offset = np.argmax(observed) if operation == "argmax" else np.argmin(observed)
                challenger = best_index + 1 + int(valid[offset])
                current = values[best_index]
                candidate = values[challenger]
                if np.isnan(current) or (
                    candidate > current if operation == "argmax" else candidate < current
                ):
                    best_index = challenger
        if not np.isnan(values[position]):
            span = position - start
            output[position] = 0.0 if span == 0 else (position - best_index) / span
    return output


def _benchmark_truncated_arg_extreme_tail(rng: np.random.Generator) -> None:
    source = rng.normal(size=100_000)
    start, end = 2, 7
    print(
        f"groupby arg-extreme truncated tail rows={len(source)}, "
        f"active span={end - start + 1}"
    )
    for operation in ("argmax", "argmin"):
        values = source.copy()
        values[start] = np.nan
        values[start + 1] = 100.0 if operation == "argmax" else -100.0
        values[start + 2:end + 1] = 0.0
        def reference(operation=operation, values=values):
            return _legacy_truncated_arg_extreme(values, operation, start, end)

        def optimized(operation=operation, values=values):
            return _prefix_arg_extreme_loop(values, operation, start, end)

        np.testing.assert_allclose(optimized(), reference(), equal_nan=True)
        old_time = _measure(reference)
        new_time = _measure(optimized)
        print(
            f"{operation:<14s} repeated scan={old_time:7.4f}s "
            f"single pass={new_time:7.4f}s speedup={old_time / new_time:5.2f}x"
        )


def main() -> None:
    print(
        f"Python {platform.python_version()} | NumPy {np.__version__} | "
        f"pandas {pd.__version__} | CPU {platform.processor() or 'unknown'}"
    )
    rng = np.random.default_rng(423_14)
    _benchmark_alpha_minmax(rng)
    _benchmark_alpha_arg_extrema(rng)
    _benchmark_truncated_arg_extreme_tail(rng)


if __name__ == "__main__":
    main()
