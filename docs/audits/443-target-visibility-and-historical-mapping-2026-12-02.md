# Execution visibility and historical configuration mapping

This review extends the public recovery evidence without another restart,
deployment, node registration or permission change. Raw historical inputs were
already saved locally; no new login or credentials were needed.

## Actual production visibility boundary

The deployed Manager's visibility module is still
server/modules/single_factor_test/execution_nodes.py. Its SHA-256 matches main
a69d6bbaa exactly. #443 moved the corresponding implementation under
nautilus_workbench; the repository path difference must not be mistaken for a
different production policy. The
[bounded runtime record](443-execution-target-visibility-2026-12-02.json)
retains the hash, versions and exact observed heartbeat timestamps.

In a bounded 20-minute, 500-line Manager log tail, 60 execution registration
requests were present. The last five returned 200 at approximately 20-second
intervals. The worker remained at one restart, and its declared Manager is
remote-main, matching the actual Manager. This argues against the earlier
startup failure or a stopped heartbeat as the explanation for the empty user
projection. It is not a direct inspection of the persisted lease.

The deployed directory retains expired rows and marks their online status;
visible_targets then filters by the caller's live per-node use decision. It
does not hide an authorized node merely because its lease expired or its offer
inventory is empty. Two focused regressions verify those boundaries and reject
execution binding in either case. Existing tests separately cover revocation
and authorization unavailability. Manager administration does not imply node use.

The node currently declares zero source offers and supports backtest and
factor_series. Even a visible, authorized node with that inventory cannot
satisfy these T/TL Bar requirements. No inventory was invented or registered.
The legacy remote-main:8000 dispatch row is a different route from a managed
node route; its offline flag cannot establish the managed node's lease status.

The remaining alternatives are a missing/denied per-node resource/use policy,
or a difference in the registered directory/projection being read. The current
user API does not expose the pre-authorization directory or policy explanation.
No direct database access, service credential or different principal was used
to get around that boundary. An already authorized operator can inspect the
existing execution_node resource for ["remote-main","remote-main-compute"],
evaluate use for the same user, and confirm the registered row/lease. That is a
read-only diagnosis, not a request to grant access or register another node.

## Offline original-Job mapping

The [mapping record](443-historical-configuration-mapping-2026-12-02.json)
records each Job's exact frozen factor refs, family fingerprints and parameters,
retained source hashes, strategy thresholds/margin settings, and old data
requirements. Each Job has seven physical listed-contract requirements plus
one continuous signal requirement. Physical UIDs remain unchanged; T.CFE or
TL.CFE remains a signal identity, never a substitute executable contract.
Current Bundle/node installation bindings remain explicitly unresolved.

All four RunSpec hashes reproduce exactly. The current editor codec preserves
each original schema-3 configuration without normalization loss. New restore
tests reproduce the original T and TL sizing pairs (0.02/0.03 and 0.035/0.045),
clock delay, warmup and roll settings. They require a new explicit execution
resolution instead of copying old unbound data requirements into a current
source binding. They do not replace a legacy engine field with Nautilus silently.

The canonical hash of the API's projected job_spec does not match the supplied
job_spec_hash, even though the nested RunSpec hash matches. Its exact difference
from the stored original bytes is not established. A compatibility/redacted
projection is therefore insufficient for a verified Job restore. The existing
restore integrity check remains intact; no replacement hash was manufactured.
The roundtrip check demonstrates configuration compatibility, not a successful
production restore or approved semantic migration.

The historical equity verifier now accepts complete retained attachment bytes
through retained_equity_page. It checks the exact Job's active manifest entries,
hashes, sizes, schemas, receipt labels/counts, currency and complete numeric
observations before using the existing comparison contract. It synthesizes no
timestamps or missing observations. All four real exports passed, each with
2,702 observations. Negative tests cover modified bytes, another Job, missing or
duplicate entries, deleted attachments, count mismatches and missing currency.
No old order/fill ledger was fabricated.

## Minimum isolated Linux route

Prefer a dedicated WSL2 Linux runner on LeoMax, separate from the recovered
public production host. The first operator action is only to establish a usable
runner: report `wsl --status` and `wsl --list --verbose` from LeoMax, enable WSL2
and a Linux distribution if required under that host's normal administrator
approval, and provide an authorized shell or Docker context. No production
node enrollment or broker credentials are needed for this acceptance fixture.

Before starting its daemon, confirm its containers/restart policies cannot
auto-start production workloads. Use Linux amd64 images with the #443 native
source/build receipt; a Windows Python installation or macOS Cargo cache is
not a substitute. Reuse an existing matching image before considering a build.
Inspect the runner's available disk and image sizes first; do not assume that
a WSL virtual disk or image cache is free storage. Stage only the reviewed
T/TL files, read-only, and record their byte total. Keep credentials in owner-only
fixture files, not chat. Do not change global WSL memory/network settings as
part of this preflight.

Use private fixture networking and unique queues, databases and output roots.
Apply the existing worker limit of two CPUs, one prefork child, 2 GiB memory
and no swap; budget Data I/O, CouchDB, identity/database, RabbitMQ and OS memory
separately. Confirm combined capacity before running. Begin with the small
window in the [worker runbook](../runbooks/nautilus-celery-worker.md), then run
each full T/TL factor mode in a fresh cgroup and compare receipts. Verify
memory.peak/OOM/swap plus CouchDB attachment bytes/hashes and fixture cleanup.
This is still a plan; no runner or fixture was started in this review.

Local work can continue without that runner: the saved source/ref mapping,
per-strategy policy review, exact original equity-clock contract and React
historical readback tests are all independent. Separate original ledger absence,
verified-Job hash provenance and Linux persistence acceptance; one must not be
silently claimed to establish the others.
