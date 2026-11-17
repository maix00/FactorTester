"""Compare complete retained equity projections from two individual Jobs."""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path

_FIELDS = ("timestamps", "values", "drawdown", "max_drawdown")


def complete_equity(pages: Iterable[dict]) -> tuple[tuple, dict]:
    """Join unsampled single-curve pages and require every source point once."""
    identity = None
    points = {}
    for page in pages:
        data = page["data"]
        sampling = data["sampling"]
        series = data["series"]
        if data["query_mode"] != "series" or len(series) != 1:
            raise ValueError("equity verification requires one series per projection")
        curve = series[0]
        source_points = sampling["source_points"]
        if type(source_points) is not int or source_points < 1:
            raise ValueError("projection has no source points")
        series_identity = (
            page["job_id"], page["artifact_name"], page["storage_server_id"],
            curve.get("currency"), curve.get("label"), source_points,
        )
        if not all(isinstance(value, str) and value for value in series_identity[:3]):
            raise ValueError("projection is missing Job, artifact or storage identity")
        if identity is not None and identity != series_identity:
            raise ValueError("projection pages have inconsistent source identity or point counts")
        identity = series_identity
        arrays = [curve[field] for field in _FIELDS]
        if not all(isinstance(array, list) for array in arrays):
            raise ValueError("equity projection fields must be arrays")
        count = len(arrays[0])
        if not count or not all(len(array) == count for array in arrays):
            raise ValueError("empty or inconsistent equity projection arrays")
        if count != sampling["visible_points"] or count != sampling["returned_points"]:
            raise ValueError("sampled equity projection cannot prove exact equivalence")
        for timestamp, *values in zip(*arrays, strict=True):
            if not (type(timestamp) is int or isinstance(timestamp, str) and timestamp.strip()):
                raise ValueError("equity timestamp must be an integer or nonempty string")
            if timestamp in points:
                raise ValueError("overlapping windows or duplicate equity timestamps")
            if not all(
                type(value) is int
                or type(value) is float and math.isfinite(value)
                or isinstance(value, Decimal) and value.is_finite()
                for value in values
            ):
                raise ValueError("equity projection has missing or nonfinite numeric observations")
            points[timestamp] = tuple(values)
    if identity is None or len(points) != identity[-1]:
        raise ValueError("equity projection is missing source points")
    return identity, points


def compare_equity(reference: Iterable[dict], replay: Iterable[dict]) -> dict:
    reference_id, left = complete_equity(reference)
    replay_id, right = complete_equity(replay)
    if reference_id[0] == replay_id[0]:
        raise ValueError("reference and replay must be distinct Jobs")
    if reference_id[3] != replay_id[3]:
        raise ValueError("equity currencies differ")
    common = left.keys() & right.keys()
    mismatches = {
        field: sum(left[stamp][index] != right[stamp][index] for stamp in common)
        for index, field in enumerate(_FIELDS[1:])
    }
    missing, extra = len(left) - len(common), len(right) - len(common)
    return {
        "reference_job": reference_id[0],
        "replay_job": replay_id[0],
        "reference_points": len(left),
        "replay_points": len(right),
        "matching_timestamps": len(common),
        "missing_timestamps": missing,
        "extra_timestamps": extra,
        "value_mismatches": mismatches,
        "exact": not (missing or extra or any(mismatches.values())),
    }


def _read_pages(paths: list[Path]):
    for path in paths:
        with path.open(encoding="utf-8") as file:
            yield json.load(file, parse_float=Decimal)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, nargs="+", required=True)
    parser.add_argument("--replay", type=Path, nargs="+", required=True)
    args = parser.parse_args()
    try:
        result = compare_equity(_read_pages(args.reference), _read_pages(args.replay))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0 if result["exact"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
