"""Read-only verification of a separately authenticated real-queue packet.

This checks saved normal HTTP responses and capability-downloaded bytes. It
does not create identities, replace authentication, run Jobs or claim that a
synthetic test is a real queue acceptance. Keep packets outside tracked code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def verify(root: Path) -> dict:
    def load(name):
        return json.loads((root / name).read_bytes())

    jobs, results, hashes = {}, {}, {}
    for case in ("A", "B", "C", "D"):
        job = load(f"job_{case}.json")
        raw = (root / f"full_result_{case}.json").read_bytes()
        result = json.loads(raw)
        artifacts = load(f"artifacts_{case}.json")["body"]["artifacts"]
        artifact = next(a for a in artifacts if a["name"] == "result")
        digest = hashlib.sha256(raw).hexdigest()
        assert artifact["content_hash"] == digest, f"{case}: artifact hash"
        assert artifact["size_bytes"] == len(raw), f"{case}: artifact length"
        assert job["status"] == "succeeded" and job["kind"] == "screening"
        assert job["port"] == 18500, f"{case}: actual local target"
        assert result["orders"] == [] and result["orders_emitted"] is False
        assert result["execution_status"] == "not_executed"
        assert result["predictive_acceptance"] is False
        assert result["qualification_certified"] is False
        assert len({m["product_ref"] for m in result["members"]}) == len(result["members"])
        jobs[case], results[case], hashes[case] = job, result, digest
    a, b, c, d = (results[k] for k in ("A", "B", "C", "D"))
    assert a["source_input_sha256"] == b["source_input_sha256"]
    assert a["parameters"]["capacity__fraction"] == .5
    assert b["parameters"]["capacity__fraction"] == .25
    assert a["parameters"] == {**b["parameters"], "capacity__fraction": .5}
    assert jobs["C"]["retry_of"] == jobs["A"]["job_id"]
    assert jobs["C"]["run_spec_hash"] == jobs["A"]["run_spec_hash"]
    assert a["decision_sha256"] == c["decision_sha256"] and hashes["A"] == hashes["C"]
    prior = {m["product_ref"]: m["pool"] for m in a["members"]}
    assert all(m["previous_pool"] == prior[m["product_ref"]] for m in d["members"])
    independent = load("independent_owner_summary_A.json")
    assert independent["http_status"] == 200
    assert independent["body"]["result"]["decision_sha256"] == a["decision_sha256"]
    negative = load("negative_policy_receipt.json")
    assert all(negative[k]["http_status"] == 404 for k in ("detail", "result_access", "retry"))
    limits = load("resource_limits.json")
    assert sum(x["memory_bytes"] for x in limits) <= 3 * 1024**3
    assert sum(x["nano_cpus"] for x in limits) <= 2 * 10**9
    return dict(
        contract="screening-real-queue-acceptance.v1", functional_checks_passed=True,
        cases={k: dict(job_id=jobs[k]["job_id"], state_counts=results[k]["state_counts"],
                       member_count=len(results[k]["members"]), artifact_sha256=hashes[k])
               for k in jobs},
        negative_owner_status={k: negative[k]["http_status"] for k in negative},
        limitations=[
            "Retrospective observed source, not OOS, qualification or investment acceptance.",
            "Operator-bound local provider; generic Bundle use-grant integration remains untested.",
            "Continuous four-case run exceeded 1536MiB; D used a clean process and cold-restored state within the same 3GiB total budget.",
            "Backend revision attestation remains explicitly unattested in these exported-source Jobs.",
            "Real broker receipt and consumption verified; publisher-confirm configuration is not certified by this packet.",
        ],
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify(args.packet.resolve())
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
