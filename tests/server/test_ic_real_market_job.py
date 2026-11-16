"""Exercise the local IC worker against a bounded read-only futures window."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest


@pytest.mark.parametrize("outputs", [[], ["ic_series", "ic_statistics"]], ids=["none", "selected"])
@pytest.mark.parametrize(
    "return_basis", ["next_open_to_open", "next_open_to_open_adjusted"],
    ids=["raw", "adjusted"],
)
def test_real_treasury_ic_job_plans_runs_and_reads_selected_artifacts(tmp_path, monkeypatch, outputs, return_basis):
    from sources.LocalCNFutures import SOURCE_DATA_DIR

    names = ("T.CFE", "TL.CFE", "TF.CFE")
    if not all((Path(SOURCE_DATA_DIR) / "main_mink" / f"{name}.parquet").is_file() for name in names):
        pytest.skip("read-only local treasury futures minute sources unavailable")

    from sources.LocalCNFutures.CNFutures import CNFutures
    from server.jobs.artifacts import resolve_artifact_path
    from server.jobs.dispatch.celery_app import execute_dispatch_payload, execute_plan_payload
    from server.jobs.dispatch.contract import DispatchMessage, RESEARCH_PROCESS_RUNNER_PATHS
    from server.jobs.dispatch.outbox import DispatchOutbox
    from server.jobs.models import JobRecord
    from server.jobs.repository.sqlite import JobRepository
    from server.jobs.states import JobStatus
    from server.services.research_run_identity import hash_run_spec
    from tools.data.types import DataColumn
    from tools.factors.FactorFamily import FactorFamily
    from tools.factors.authoring import ColumnRef
    from tools.factors.formula_identity import freeze_factor_identity

    class AcceptanceFactor(FactorFamily):
        source_freq = "1min"

        @staticmethod
        def factor_expr():
            return ColumnRef(DataColumn.CLOSE)

    factor = AcceptanceFactor().get_factor(**{"$F": "1min", "$Rev": "0"})
    frozen = freeze_factor_identity(
        owner_ref="fixture", family_alias="AcceptanceFactor", factor_alias=factor.alias,
        family_formula_fingerprint="a" * 64, self_formula_fingerprint="b" * 64,
    )
    products = {name: CNFutures(name) for name in names}
    # Keep the test's publication identity and selection independent of the
    # user's mutable factor library and product-group definitions.
    monkeypatch.setattr(
        "tools.products.product_path_selection.resolve_products_from_paths",
        lambda paths: (paths, [products[path] for path in paths]),
    )
    monkeypatch.setattr(
        "server.modules.shared.factor_param_resolver.resolve_factor_param_value",
        lambda value, **_: factor if value["ref"] == frozen["ref"] else None,
    )
    # The calculation uses bars only. Suppress unrelated current fee refresh.
    monkeypatch.setattr("sources.LocalCNFutures.FeeData.load_latest", pd.DataFrame)
    monkeypatch.setenv("GTHT_JOB_ARTIFACT_ROOT", str(tmp_path / "artifacts"))
    run_spec = {
        "run_spec_version": 4,
        "configuration": {"shared": {"factors": [frozen]}, "analyses": {"ic": {}}},
        "output_requests": outputs,
    }
    spec = {
        "_owner": "fixture", "run_id": "ic-market", "run_spec": run_spec,
        "factors": [frozen], "product_path_selection_id": "treasuries",
        "paths": list(names), "start_date": "2025-05-19", "end_date": "2025-05-22",
        "forward_return_horizons": {"sampling": "explicit", "bases": ["2m"], "multipliers": [1]},
        "ic_lags": [0], "ic_correlation": "rank", "return_price_basis": return_basis,
    }
    database = tmp_path / "jobs.sqlite"
    repository = JobRepository(database)
    job = repository.create(JobRecord(
        job_id="ic-market", run_id="ic-market", kind="ic", owner="fixture",
        owner_issuer="https://identity.invalid/realms/test", owner_subject="fixture-subject",
        workspace_id="fixture-workspace", status=JobStatus.SUBMITTED, deployment_id="fixture",
        service_port=8001, runner_path=RESEARCH_PROCESS_RUNNER_PATHS["ic"], job_spec=spec,
        run_spec_hash=hash_run_spec(run_spec),
    ))
    planned = repository.claim_planning(job.job_id, job.attempt)
    message = DispatchMessage(
        job.job_id, job.attempt, job.deployment_id, job.run_spec_hash,
        planned.job_spec_hash, job.service_port,
    )
    assert execute_plan_payload(message.to_dict(), repository=repository)["status"] == "planned"
    source_plan = repository.require(job.job_id).execution_plan["ic_roll_sources"]
    assert all(
        source_plan["product_members"][name]["MIN1"] == "LocalCNFuturesMIN1"
        for name in names
    )
    revision = source_plan["member_revisions"]["LocalCNFuturesMIN1"]
    assert len(revision) == 64
    queued = DispatchOutbox(database).get((job.job_id, job.attempt))
    outcome = execute_dispatch_payload(queued.message.to_dict(), repository=repository)
    completed = repository.require(job.job_id)
    assert outcome["status"] == "succeeded", completed.error

    receipts = completed.result_summary["provenance"]["continuous_adjustment_inputs"]
    if return_basis.endswith("_adjusted"):
        (receipt,) = receipts
        assert receipt["source_member"] == "LocalCNFuturesMIN1"
        assert receipt["frequency"] == "MIN1"
        assert receipt["source_revision"] == revision
        assert receipt["operator"]["anchor"] == "latest_contract"
        assert receipt["product_count"] == 3
        assert receipt["rolls_in_observed_windows"] >= 2
        assert len(receipt["inputs_sha256"]) == 64
    else:
        assert receipts == []

    artifacts = {item["name"]: item for item in repository.list_artifacts(job_id=job.job_id, owner=job.owner)}
    if not outputs:
        assert artifacts == {}
        return
    assert set(artifacts) == {
        "ic_series_data", "ic_series_report", "ic_series_receipt",
        "ic_statistics_data", "ic_statistics_csv", "ic_statistics_receipt",
    }
    metadata = artifacts["ic_statistics_data"]
    table = json.loads(resolve_artifact_path(
        metadata["relative_path"], expected_hash=metadata["content_hash"],
    ).read_text())
    assert len(table["rows"]) == 1
    row = table["rows"][0]
    assert row["factor_ref"] == frozen["ref"]
    assert row["n_signal_observations"] > 100
    assert -1 <= row["mean_ic"] <= 1

    if return_basis.endswith("_adjusted"):
        # A retry supplies the previous input hashes. Change one of the
        # provider's actual roll inputs while leaving the RunSpec intact.
        from dataclasses import replace

        source = products[names[0]].MIN1.get_current_source()
        original_reader = source.read_adjustment_rolls

        def changed_rolls(windows, **kwargs):
            result = original_reader(windows, **kwargs)
            product = products[names[0]]
            first, *remaining = result[product]
            return {**result, product: ((first[0], first[1] * 1.01, first[2]), *remaining)}

        monkeypatch.setattr(source, "read_adjustment_rolls", changed_rolls)
        retry = repository.create(replace(
            job, job_id="ic-market-retry", retry_of=job.job_id, attempt=2, job_spec={
                **spec,
                "_expected_ic_adjustment_input_hashes": completed.result_summary[
                    "continuous_adjustment_input_hashes"
                ],
            }, job_spec_hash="",
        ))
        planned = repository.claim_planning(retry.job_id, retry.attempt)
        message = DispatchMessage(
            retry.job_id, retry.attempt, retry.deployment_id, retry.run_spec_hash,
            planned.job_spec_hash, retry.service_port,
        )
        assert execute_plan_payload(message.to_dict(), repository=repository)["status"] == "planned"
        queued = DispatchOutbox(database).get((retry.job_id, retry.attempt))
        retried = execute_dispatch_payload(queued.message.to_dict(), repository=repository)
        assert retried["status"] == "failed"
        assert repository.require(retry.job_id).error["code"] == "ic_adjustment_inputs_changed"
        assert repository.list_artifacts(job_id=retry.job_id, owner=retry.owner) == []

        # Freeze another attempt first, then replace the on-disk source path
        # for that worker only. The published source is never modified.
        from sources.LocalCNFutures import ROLLER_INFO_PATH

        monkeypatch.setattr(source, "read_adjustment_rolls", original_reader)
        late_change = repository.create(replace(
            job, job_id="ic-market-late-change", job_spec_hash="",
        ))
        planned = repository.claim_planning(late_change.job_id, late_change.attempt)
        message = DispatchMessage(
            late_change.job_id, late_change.attempt, late_change.deployment_id,
            late_change.run_spec_hash, planned.job_spec_hash, late_change.service_port,
        )
        assert execute_plan_payload(message.to_dict(), repository=repository)["status"] == "planned"
        queued = DispatchOutbox(database).get((late_change.job_id, late_change.attempt))
        changed_path = tmp_path / "changed-roller.parquet"
        changed_path.write_bytes(Path(ROLLER_INFO_PATH).read_bytes() + b"changed")
        monkeypatch.setattr("sources.LocalCNFutures.ROLLER_INFO_PATH", str(changed_path))
        changed = execute_dispatch_payload(queued.message.to_dict(), repository=repository)

        assert changed["status"] == "failed"
        assert "roll source revision changed after planning" in repository.require(late_change.job_id).error["message"]
        assert repository.list_artifacts(job_id=late_change.job_id, owner=late_change.owner) == []
