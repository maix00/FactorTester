"""Compare complete retained equity projections from two individual Jobs."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path

_FIELDS = ("timestamps", "values", "drawdown", "max_drawdown")


def retained_equity_page(job_id: str, manifest: dict, data_bytes: bytes, receipt_bytes: bytes) -> dict:
    """Read a complete retained curve, checking its original manifest and receipt.

    This adapter describes actual attachment bytes, not sampled API pages. It
    never fills timestamps, interpolates observations or manufactures a Job.
    """
    artifacts = manifest.get("artifacts", [])
    values = []
    for name, raw in (("equity_curve_data", data_bytes), ("equity_curve_receipt", receipt_bytes)):
        entries = [item for item in artifacts if item.get("name") == name]
        if len(entries) != 1 or entries[0].get("job_id") != job_id:
            raise ValueError("equity attachment requires one manifest entry for the exact Job")
        entry = entries[0]
        if (entry.get("state") != "active" or len(raw) != entry.get("size_bytes")
                or hashlib.sha256(raw).hexdigest() != entry.get("content_hash")):
            raise ValueError("equity attachment bytes do not match the active manifest")
        value = json.loads(raw, parse_float=Decimal)
        if value.get("artifact_kind") != "equity_curve" or value.get("schema_version") != 1:
            raise ValueError("unsupported retained equity schema")
        values.append(value)
    data, receipt = values
    if len(data.get("series", [])) != 1 or len(receipt.get("series", [])) != 1:
        raise ValueError("equity verification requires one retained curve")
    curve, declared = data["series"][0], receipt["series"][0]
    if not curve.get("label") or curve["label"] != declared.get("label"):
        raise ValueError("retained equity receipt labels differ")
    count = declared.get("points")
    if type(count) is not int or count < 1 or any(
        not isinstance(curve.get(field), list) or len(curve[field]) != count for field in _FIELDS
    ):
        raise ValueError("retained equity receipt does not cover every observation")
    page = {
        "job_id": job_id, "artifact_name": "equity_curve_data",
        "storage_server_id": manifest.get("storage_server_id"),
        "data": {"query_mode": "series", "series": [curve], "sampling": {
            "source_points": count, "visible_points": count, "returned_points": count,
        }},
    }
    complete_equity([page])
    return page


def _timestamp_ns(value: object, integer_unit: str) -> int:
    from pandas import Timestamp

    if type(value) is int:
        return Timestamp(value, unit=integer_unit, tz="UTC").value
    if isinstance(value, str) and value.strip():
        timestamp = Timestamp(value)
        if timestamp.tzinfo is not None:
            return timestamp.value
    raise ValueError("equity timestamp requires an integer or a timezone-aware datetime")


def complete_equity(pages: Iterable[dict], *, integer_unit: str = "ms") -> tuple[tuple, dict]:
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
        currency = curve.get("currency")
        if not isinstance(currency, str) or not currency.strip():
            raise ValueError("equity projection requires an explicit currency")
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
            timestamp_ns = _timestamp_ns(timestamp, integer_unit)
            if timestamp_ns in points:
                raise ValueError("overlapping windows or duplicate equity timestamps")
            if not all(
                type(value) is int
                or type(value) is float and math.isfinite(value)
                or isinstance(value, Decimal) and value.is_finite()
                for value in values
            ):
                raise ValueError("equity projection has missing or nonfinite numeric observations")
            points[timestamp_ns] = tuple(values)
    if identity is None or len(points) != identity[-1]:
        raise ValueError("equity projection is missing source points")
    return identity, points


def compare_equity(
    reference: Iterable[dict], replay: Iterable[dict], *,
    reference_integer_unit: str = "ms", replay_integer_unit: str = "ms",
) -> dict:
    reference_id, left = complete_equity(reference, integer_unit=reference_integer_unit)
    replay_id, right = complete_equity(replay, integer_unit=replay_integer_unit)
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
    parser.add_argument("--reference-integer-unit", choices=("s", "ms", "us", "ns"), default="ms")
    parser.add_argument("--replay-integer-unit", choices=("s", "ms", "us", "ns"), default="ms")
    args = parser.parse_args()
    try:
        result = compare_equity(
            _read_pages(args.reference), _read_pages(args.replay),
            reference_integer_unit=args.reference_integer_unit,
            replay_integer_unit=args.replay_integer_unit,
        )
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))
    return 0 if result["exact"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
