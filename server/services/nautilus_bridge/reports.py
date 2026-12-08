"""Export NautilusTrader's own post-run reports as bounded Job artifacts."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import tempfile
from contextlib import ExitStack
from importlib import metadata
from pathlib import Path
from typing import Any

from server.jobs.report_outputs.native_backtest import (
    MARKET_BARS, NATIVE_REPORT_FILES, PORTFOLIO_EQUITY, PORTFOLIO_EQUITY_FILE,
    RESTING_PRICES, RESTING_PRICES_FILE,
)

from .account_ledger import write_account_ledger
from .order_ledgers import write_order_ledgers
from .market_report import write_market_bars_report
from .position_ledger import write_position_ledger
from .report_files import BoundedTextWriter

def _record(path: Path) -> dict[str, object]:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"name": path.name, "size_bytes": path.stat().st_size,
            "sha256": digest.hexdigest()}


def _write_turnover_report(engine: Any, directory: Path, limit: int):
    from nautilus_trader._libnautilus import backtest_turnover_report

    report = json.loads(backtest_turnover_report(engine))
    with BoundedTextWriter(directory / "turnover.csv", limit, compress_on_limit=True) as output:
        writer = csv.DictWriter(output, fieldnames=(
            "account_id", "utc_date", "fills", "currency", "opening_equity",
            "executed_notional", "turnover", "unavailable_reason",
        ))
        writer.writeheader()
        writer.writerows(report["rows"])
    return output.path, {
        "basis": "utc_daily_fill_notional_over_opening_equity",
        "accounts": report["accounts"],
    }


def equity_snapshot_end_ns(window: dict) -> int:
    """Include only the attested final signal publication microstep."""
    end = window.get("performance_end_ns", (1 << 64) - 1)
    publication = window.get("performance_publication_end_ns", end)
    if (type(end) is not int or type(publication) is not int
            or not 0 <= end <= publication <= (1 << 64) - 1
            or publication - end > 1):
        raise ValueError("equity publication bound differs from its source window")
    return publication


def export_backtest_reports(
    engine: Any,
    destination: Path,
    *,
    max_artifact_bytes: int = 32 * 1024 * 1024,
    performance_window: dict | None = None,
    evaluation_split_date: str | None = None,
    strategy_runtime_ids: dict[str, str] | None = None,
    output_requests: frozenset[str],
    market_catalogs=(), market_inputs_sha256: str = "",
) -> dict[str, object]:
    """Write a native tearsheet and reports after a completed backtest.

    The caller owns a fresh, private Job artifact directory and runs this
    function in an isolated worker with a hard memory limit.  The receipt is
    published with the artifacts: a partial export must never be presented
    as complete. Account rows are grouped by venue and preserve the native
    order within each venue.
    This does not turn NautilusTrader's HTML into trusted Manager UI code.
    """
    selected = output_requests
    if not selected or not selected.issubset(NATIVE_REPORT_FILES):
        raise ValueError("native report export requires registered output requests")
    if max_artifact_bytes <= 0:
        raise ValueError("max_artifact_bytes must be positive")
    if evaluation_split_date is not None and performance_window is None:
        raise ValueError("evaluation split requires a frozen performance window")
    destination = Path(destination)
    if destination.exists():
        raise FileExistsError("Nautilus report destination already exists")
    destination.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix=".nautilus-", dir=destination.parent) as raw:
        staging = Path(raw)
        files = []
        if MARKET_BARS in selected:
            files.extend(write_market_bars_report(
                staging, market_catalogs, market_inputs_sha256=market_inputs_sha256, max_bytes=max_artifact_bytes,
            ))
        if RESTING_PRICES in selected:
            from nautilus_trader._libnautilus import write_backtest_resting_prices

            price_lines = staging / RESTING_PRICES_FILE
            write_backtest_resting_prices(engine, str(price_lines), max_artifact_bytes)
            files.append(price_lines)
        if PORTFOLIO_EQUITY in selected:
            from nautilus_trader._libnautilus import write_backtest_equity

            equity = staging / PORTFOLIO_EQUITY_FILE
            window = performance_window or {}
            write_backtest_equity(
                engine, str(equity), max_artifact_bytes,
                window.get("performance_start_ns", 0),
                equity_snapshot_end_ns(window),
            )
            files.append(equity)
        return_segments = None
        if "backtest_report" in selected:
            from nautilus_trader.analysis import create_tearsheet

            html = staging / "tearsheet.html"
            if performance_window is None:
                create_tearsheet(engine=engine, output_path=str(html))
            else:
                return_segments = _create_windowed_tearsheet(
                    engine, html, performance_window, evaluation_split_date=evaluation_split_date,
                )
            if not html.is_file() or html.stat().st_size == 0:
                raise RuntimeError("NautilusTrader did not produce a tearsheet")
            if html.stat().st_size > max_artifact_bytes:
                raise ValueError("Nautilus tearsheet exceeds the per-artifact limit")
            files.append(html)

        with ExitStack() as stack:
            ledgers = {
                name: stack.enter_context(BoundedTextWriter(
                    staging / NATIVE_REPORT_FILES[name][2], max_artifact_bytes,
                    compress_on_limit=True,
                ))
                for name in ("backtest_orders", "backtest_fills", "backtest_order_events",
                             "backtest_positions", "backtest_account")
                if name in selected
            }
            if any(name in ledgers for name in ("backtest_orders", "backtest_fills", "backtest_order_events")):
                write_order_ledgers(
                    engine, ledgers.get("backtest_orders"), ledgers.get("backtest_fills"),
                    events=ledgers.get("backtest_order_events"),
                )
            if positions := ledgers.get("backtest_positions"):
                write_position_ledger(engine, positions)
            if account := ledgers.get("backtest_account"):
                write_account_ledger(engine, account)
        files.extend(ledger.path for ledger in ledgers.values())
        turnover = (
            _write_turnover_report(
                engine, staging, max_artifact_bytes,
            ) if "backtest_turnover" in selected else None
        )
        if turnover is not None:
            files.append(turnover[0])

        if any(not path.is_file() for path in files):
            raise RuntimeError("NautilusTrader did not produce all reports")
        if any(path.stat().st_size > max_artifact_bytes for path in files):
            raise ValueError("Nautilus report exceeds the per-artifact limit")
        receipt: dict[str, object] = {
            "engine": "nautilus_trader",
            "engine_version": metadata.version("nautilus_trader"),
            "performance_window": performance_window,
            "artifacts": [_record(path) for path in files],
            "output_requests": sorted(selected),
        }
        if evaluation_split_date is not None and "backtest_report" in selected:
            receipt["evaluation_split_date"] = evaluation_split_date
        if strategy_runtime_ids:
            receipt["strategy_runtime_ids"] = strategy_runtime_ids
        if return_segments is not None:
            receipt["return_segments"] = return_segments
        if turnover is not None:
            receipt["turnover"] = turnover[1]
        receipt_path = staging / "nautilus_receipt.json"
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        if receipt_path.stat().st_size > max_artifact_bytes:
            raise ValueError("Nautilus receipt exceeds the per-artifact limit")
        # A single directory rename keeps the receipt and its checksummed
        # files visible together to Job readers.
        os.replace(staging, destination)
        return receipt


def _native_return_statistics(values, statistics):
    if not values:
        return {}
    result = {}
    for statistic_type in statistics:
        statistic = statistic_type()
        value = statistic.calculate_from_returns(values)
        if value is not None and math.isfinite(value):
            result[statistic.name] = value
    return result


def _create_windowed_tearsheet(engine, path, window, *, evaluation_split_date=None):
    """Use Nautilus returns/statistics, restricted to the formal period.

    Raw CSVs remain complete audit records. The pinned native returns resolver
    is reused; no second finance calculator or replay is introduced.
    """
    import pandas as pd
    from nautilus_trader.analysis import create_tearsheet_from_stats
    import nautilus_trader.analysis as analysis
    eligible = window["performance_eligible"]
    start = pd.Timestamp(window["performance_start_ns"], unit="ns", tz="UTC")
    end = pd.Timestamp(window["performance_end_ns"], unit="ns", tz="UTC")
    returns = pd.Series(dtype=float)
    stats_pnls, stats_general, stats_returns = {}, {}, {}
    return_segments = None
    run_info = {
        "Performance start": start.isoformat(),
        "Performance end": end.isoformat(),
        "Warmup mode": window["settings"]["mode"],
        "Performance eligible": str(eligible),
    }
    if eligible:
        from nautilus_trader.analysis.tearsheet import _resolve_tearsheet_returns

        result = engine.get_result()
        stats_pnls, stats_general = dict(result.stats_pnls), dict(result.stats_general)
        del result
        returns = _resolve_tearsheet_returns(engine)
        if not returns.empty:
            returns.index = pd.to_datetime(returns.index, utc=True)
            returns = returns.loc[(returns.index >= start.normalize()) & (returns.index <= end)]
        raw = {
            timestamp.value: float(value)
            for timestamp, value in returns.items()
            if math.isfinite(value)
        }
        statistics = (
            analysis.ReturnsVolatility, analysis.ReturnsSkewness, analysis.ReturnsKurtosis,
            analysis.ReturnsAverage, analysis.ReturnsAverageLoss, analysis.ReturnsAverageWin,
            analysis.SharpeRatio, analysis.SortinoRatio, analysis.TailRatio, analysis.ProfitFactor,
            analysis.RiskReturnRatio, analysis.MaxDrawdown,
        )
        stats_returns = _native_return_statistics(raw, statistics)
        if evaluation_split_date is not None:
            cutoff = pd.Timestamp(evaluation_split_date, tz="UTC") + pd.Timedelta(days=1)
            in_sample = {stamp: value for stamp, value in raw.items() if stamp < cutoff.value}
            out_of_sample = {stamp: value for stamp, value in raw.items() if stamp >= cutoff.value}
            return_segments = {
                "full": {"observations": len(raw), "statistics": stats_returns},
                "in_sample": {
                    "observations": len(in_sample),
                    "statistics": _native_return_statistics(in_sample, statistics),
                },
                "out_of_sample": {
                    "observations": len(out_of_sample),
                    "statistics": _native_return_statistics(out_of_sample, statistics),
                },
            }
            run_info["In-sample through (UTC date)"] = evaluation_split_date
            run_info["In-sample daily returns"] = str(len(in_sample))
            run_info["Out-of-sample daily returns"] = str(len(out_of_sample))
    create_tearsheet_from_stats(
        stats_pnls=stats_pnls, stats_returns=stats_returns, stats_general=stats_general,
        returns=returns, output_path=str(path), engine=engine,
        title=(
            "NautilusTrader · formal performance" if eligible
            else "Diagnostic only · warmup disabled · no formal performance"
        ),
        run_info=run_info,
    )
    return return_segments
