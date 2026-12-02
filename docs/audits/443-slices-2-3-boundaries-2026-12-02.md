# Native factor and strategy migration boundaries

Observed 2026-12-02 Asia/Taipei on #443. This extends
[the integration inventory](443-historical-and-integration-review-2026-12-02.md)
with producer/consumer contracts for functional slices 2 and 3.

## Operator inputs needed

### Original Job comparison

Update after public recovery: the four packets and available selected attachments
were read through the formal API. Manual export is no longer required. See
[the readback and remaining limits](443-public-historical-readback-2026-12-02.md).
The following records the earlier prerequisite; absent order/fill artifacts
must remain absent rather than being reconstructed.

Provide an authorized read-only export location for the four corrected-report
Jobs already listed in paper-duration-reference-2026-11-03.json:

- b9f55303ad454ccc85df3de83cb114ef
- 4cc0b3ef8407403ba5eb2932d9ecda73
- 7f115a04a7df4551982f8c8dac34c99e
- a48b865b2fae454bbd8f54a4bae3d1de

The export must contain each complete frozen Job/RunSpec and execution settings,
its source manifest and available matching source bytes, and retained orders,
fills and complete unsampled equity pages with attachment hashes. Include
trading-rule, fee/margin and sampling settings or explicitly record their
absence. Supply file locations or a scoped export mechanism. Credentials do
not belong in chat or the export.

This supplies the original side of the comparison. The prior inventory already
recorded missing local packets and source versions. No repeated attachment
search is required. If an attachment was never retained, preserve that absence
and state which comparison remains unprovable.

After export, verify hashes, freeze the reviewed old-to-new ref/configuration
mapping, reconcile warmup and signal availability, and compare contract-level
orders/fills, account costs and the original equity grid. Keep the separate
DayScope variants out of the corrected TsDurDev(N=1d) pair's results.

### Isolated Linux acceptance

Provide a usable Linux Docker context/runner whose owner confirms that starting
its daemon cannot auto-start production containers. Starting the existing
Docker Desktop daemon alone does not prove isolation. LeoMax can provide the
runner after WSL2/Linux-container access is enabled and verified; a ChatGPT
device connection supplies no node enrollment or execution permission.

Before starting anything, inspect that context's existing containers, networks,
mounts and restart policies. Identify a tested Linux amd64 image with matching
Alpha/Nautilus composition ABI and a read-only Local Bundle data mount.
Review exact names and commands for dedicated RabbitMQ, CouchDB, Keycloak
fixture and Data I/O services, unique queues/database/output roots and
owner-only temporary credential files. Publish no acceptance service publicly.

Budget the worker at 2 CPUs, one prefork child, prefetch one and a 2 GiB
cgroup v2 limit with swap disabled. Budget Data I/O, broker, identity, CouchDB
and OS headroom separately. Verify the hard limit and OOM counters; sampled
process RSS alone cannot establish them. These prerequisites do not authorize
production worker startup, LeoMax registration or new production grants.

Then use the existing tests.benchmarks.verify_native_celery_job entrypoint in
[the worker runbook](../runbooks/nautilus-celery-worker.md).
Run a small fixture, then separate full-window incremental and precomputed
runs, passing the first receipt through --compare-receipt.
Full diagnostic floors are 1,151,700 Bars and 148,278 orders, with
TR_MAX_INPUT_BARS=2000000 and --cgroup-memory-mib 2048.
Verify terminal worker identity, source coverage, cgroup peak/OOM/swap,
CouchDB attachment bytes/hashes, cross-mode order/fill/equity digests and cleanup.
Formal warmup/performance and historical Job equivalence require separate
acceptance beyond this diagnostic capacity run.

## Semantic dependency graph

~~~mermaid
flowchart TD
  A["Alpha pin: expression, Rust kernels, Nautilus adapter"] --> C["Composition Cargo.lock and extension ABI"]
  B["Nautilus pin: data, matching, fee and report APIs"] --> C
  A --> E["Host parameters and Alpha batch/incremental plans"]
  D["Source installation, typed catalog, clocks and routes"] --> E
  C --> E
  D --> F["Frozen RunSpec and execution binding"]
  E --> F
  F --> G["Alpha strategy consumers and per-strategy policy"]
  D --> H["Bound physical contract fee/margin timelines"]
  H --> G
  C --> G
  G --> I["Nautilus matching, positions and portfolio"]
  I --> J["Selected native reports and factor series"]
  L["Per-test output registry"] --> F
  L --> J
  J --> K["Job artifact receipt, persistence and React reader"]
~~~

## Concrete contracts and feat gaps

| Boundary | Current #443 contract | Shared feat gap |
| --- | --- | --- |
| Vendor/runtime | Alpha 1e88eda062556fbb415c253bf5ecc0d863088569, Nautilus 850675772f632ceeb7f81dd7a42f645bff72e270; composition uses their source paths and lockfile | feat pins Alpha 78008d830a1e54aef4cdee06507fa3b3a0101586 and Nautilus fd9b4e1ea467e3e344ff06416bc1ca12505424f7. Both advertise Nautilus 2.0.0rc8, so package version equality cannot certify ABI/source equality. |
| Source input | Installation, Bundle/member/version/fingerprint, source revision, typed signal/physical route, exact file inventory and availability clocks | Data I/O stream protocol, cancellation and descriptor ownership changes span client, service and protocol. Both peers need the same contract. |
| Frozen execution | Backtest contract v4 and bridge contract v3; source selection remains separate from portable requirements; Alpha factor operators own adjustment semantics | feat lacks those constants in version.py, replay/run_spec.py and server/jobs/planning/research_execution.py. Their callers and schema must move together. |
| Strategy policy | Alpha Rust consumers use explicit factor-role slots and per-strategy order/sizing policy; fees bind the selected physical installation | Template revisions, role compilation, source-bound fee schedule and execution rules must accompany consumers. Nautilus owns matching. |
| Outputs | Per-test names select ledgers, equity and factor series independently; receipts enumerate selected files | feat lacks server/jobs/report_outputs/native_backtest.py and web/app/src/components/nautilus-job-results.tsx. Registry, runner selection, artifact API and React readers are a joint boundary. |

Git object/file checks and source inspection used feat 12524360c as baseline.
The graph expresses semantic requirements, not a certified minimal set of
cherry-pick SHAs. Retire old callers only after their new producer/consumer
boundary passes its regression and UI checks.

## Reusable boundary regression

~~~bash
scripts/test.sh \
  tests/server/test_nautilus_strategy_family_runspec.py \
  tests/server/test_nautilus_bridge_adjustment_inputs.py \
  tests/server/test_nautilus_bridge_historical_fees.py \
  tests/server/test_nautilus_catalog_replay.py
~~~

All 99 cases passed on macOS arm64 GTHT. The normal commit hook reran them
successfully. Native validation reused the composition binary, with no new
wheel build. The formal RunSpec test executes both Rust modes through a real
engine and bounded real T/TL catalog samples. Resolver/staging and source
metadata include fixtures, so this does not replace remote authentication or
CouchDB acceptance.

New coverage independently selects orders, positions, account, equity and
turnover reports and checks exact file sets, byte lengths and hashes.
Added identity cases reject catalogs from changed Managers, installations,
Bundle/members or Bar types, and reject fees from changed source identity or
Bundle revisions before provider reads. The roll-clock case checks minus one,
zero and plus one nanosecond at the transition, including a future Monday
trading-day label. A not-yet-closed session cannot supply a roll ratio.

The same suite covers cross-Bundle/node ratio inputs, same-product series
variants, actual native fee-clock transitions, physical-contract identity,
frozen Parquet inventories and shared strategy plans.
Run this boundary suite when porting slice 2 and again when enabling slice 3.
Run selected-output Job/API and React browser tests before retiring old readers.
Finish with isolated Linux persistence/capacity acceptance after the operator
prerequisites above are satisfied.
