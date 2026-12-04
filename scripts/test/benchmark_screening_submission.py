"""Replay a captured submission's JSON projection, without auth/network/Jobs.

Only Python allocation during projection/serialization is measured. Input
parsing and browser/server RSS are deliberately outside this microbenchmark.
"""
import argparse
import gc
import json
from pathlib import Path
import statistics
import time
import tracemalloc

from server.services.research_report_presentations import submission_run_projection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    body = json.loads(args.receipt.read_bytes())["body"]
    samples = {}
    for mode in ("captured", "reference"):
        rows = []
        for _ in range(3):
            gc.collect()
            tracemalloc.start()
            start = time.perf_counter()
            value = body
            if mode == "reference":
                run, presentation = submission_run_projection(body["run"])
                value = {**body, "run": run, "report_projection": {
                    **body["report_projection"], "run_spec": presentation,
                }}
            encoded = json.dumps(value, ensure_ascii=False).encode()
            elapsed = time.perf_counter() - start
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            rows.append(dict(uncompressed_json_bytes=len(encoded),
                             python_allocation_peak_bytes=peak, seconds=elapsed))
            del encoded
        samples[mode] = dict(samples=rows, median_seconds=statistics.median(r["seconds"] for r in rows))
    args.output.write_text(json.dumps({
        "input_saved_pretty_bytes": args.receipt.stat().st_size,
        "measurement": "Manager JSON serializer replay, not a live HTTP transfer or browser p95",
        "sample_count_per_mode": 3, "results": samples,
    }, indent=2))


if __name__ == "__main__":
    main()
