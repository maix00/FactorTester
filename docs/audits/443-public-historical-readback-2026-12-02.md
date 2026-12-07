# Original T/TL Job evidence after public recovery

The recovered public Manager supplied all four corrected-report historical Jobs
through its formal Job API on 2026-12-02. The
[bounded evidence record](443-public-historical-readback-2026-12-02.json)
retains response hashes, frozen configuration identities, artifact manifests,
verified download hashes and comparison limits. This updates the earlier
[local absence inventory](443-historical-evidence-inventory-2026-12-02.json):
that inventory remains accurate for its original local search, but an operator
no longer needs to export the four packets manually.

## Verified readback

The App-managed Manager CLI used a fresh endpoint-scoped OAuth device session
for the existing authorized user. Public TLS used the process-local certificate
obtained through the existing authenticated SSH connection. Commands were
jobs show, artifacts list and artifacts download. No production Job was created,
retried or modified; no missing attachment was restored. These were API reads
and ordinary artifact transfers, not a claim of database-only access.

All four Jobs report succeeded and retain their original job_spec, configuration,
execution_plan and read-through compatibility metadata. Each run_spec_hash,
source_revision and complete metric mapping exactly matches the November
reference. Historical `engine=native` is a stored legacy value; it does not
certify that those original Jobs ran through today's Nautilus bridge.

Twenty selected attachments totaling 1,049,837 bytes were downloaded and checked
against the manifest's content_hash and byte count. They comprise one shared
set of four factor sources and each Job's product scope, strategy source,
equity data and equity receipt. Duplicate source bytes were not downloaded for
the other Jobs, and HTML equity reports were not needed for this comparison.
The raw packets and private source bytes remain under the ignored, owner-only
.artifacts/acceptance/443-public-history-2026-12-02 directory. Total local export
storage is about 1.7 MiB. No native build or new compilation cache was needed.

Each equity file contains one CNY curve with 2,702 strictly increasing, unique
timestamps. All four use exactly the same timestamp grid. All four arrays
(timestamps, values, drawdown, max_drawdown) have the receipt's declared count;
numeric observations are finite. Final/initial equity return and the maximum
drawdown reproduce the corresponding summary percentages within 1e-8 percentage
points, accounting for serialized rounding. This verifies the historical
evidence's internal consistency, not its equivalence to a new engine.

The summary field equity_curve_points_persisted is false despite readable,
hash-verified equity attachments. Attachment bytes and receipts are the evidence
here; that flag alone cannot establish that the curve is missing.

## Remaining historical boundaries

The manifests contain nine entries per Job and no order/fill ledger. These
missing historical outputs stay missing. Exact trade-by-trade comparison cannot
be certified from the available export. Original equity is now available;
earlier native diagnostics used a different snapshot grid (878 points), so
interpolation must not be presented as exact historical equivalence.

The retained four source hashes match the current local source bytes. Two
earlier formula-registry snapshots have different source hashes. Manifest byte
integrity does not prove that a stored family_formula_fingerprint corresponds
to those bytes. Preserve both provenances and resolve the reviewed mapping
before freezing a new run; do not substitute current factor refs silently.

The historical data requirements identify LocalCNFuturesContractMIN1, contracts,
columns, frequency and date range. They lack the immutable Bundle installation,
node identity, exact Bar-file inventory hash and fee-rule revision required by
the new source-bound replay. The recovered settings allow a concrete mapping
review, but do not justify silently filling those missing provenance fields.
The original per-Job margin targets/caps must remain separate; the earlier
combined T/TL diagnostic used a common 0.02 target.

## Worker visibility and isolated acceptance

Manager health and artifact reads recovered, and the dispatch outbox showed
pending=0, publishing=0, failed=0 and dead=0. Its remote-main:8000 legacy target
still reported worker_online=false. The separate execution-target API returned
success with zero targets visible to this same user. Because the Manager CLI
does not expose that endpoint, one bounded GET used the same isolated OAuth
session through its HTTP client. No host service credential or browser cookie
was substituted.

The dispatch overview checks the Manager/port route; managed nodes register
under distinct route IDs and require node-use grants. These observations do
not establish whether the global node directory is empty or registration has
failed. They do establish that no schedulable target for this user was verified.
No production registration or permission was changed to make it appear online.

Linux persistence/cgroup acceptance still requires one reachable **dedicated**
Linux runner/context whose owner confirms its daemon cannot auto-start
production services. For LeoMax, enable WSL2/Linux-container access and provide
that runner endpoint; no production enrollment is needed for the fixture.
The recovered public production daemon is not that fixture. See the exact
budgets and fixture steps in the
[slice prerequisites](443-slices-2-3-boundaries-2026-12-02.md).

Independent next work can use the saved export offline: review source-to-ref
and strategy mappings, preserve each original sizing/fee setting, and define
native equity observations at the original timestamps. Existing React readback
tests and the bounded native batch/incremental parity tests remain executable
without Docker. The historical packets no longer require user action; unavailable
ledgers are an explicit limit rather than a request to reconstruct missing data.
