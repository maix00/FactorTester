# #443 public release result — 2026-12-07

Main `6be6a9b99dcc417c129a4e182bb11e5028ccfb81` is published on the public
Manager. Image ID is `sha256:035107a4471d7a513f899907300be8f9873322987bccae76286b34efcb6b4845`.
The qualified full gate passed 6,567 tests (11 skipped); the later packaging-only
fix passed its 247-test normal task/feat/main hooks and actual Linux source-free
CLI startup. Rust wheels and the unchanged Python dependency snapshot were reused.
Three affected running source files match the published checkout hashes.

The normal release created a PostgreSQL backup and restored it into a temporary
verification database (11 public tables); the original PostgreSQL container was
preserved. Research Graph dry-run found zero retired tables, rows, files or
references, no blockers and no required migration. A concurrent one-off dry-run
initially failed because the application owns its explicitly reserved network
addresses; the normal bounded stop/preflight/start sequence subsequently passed.
No network, firewall or address allocation changed.

Authorized pagination before and after release returned exactly the same 449 Job
IDs and states: 375 succeeded, 70 failed, four cancelled, no active Jobs. This is
normal API listing, which may perform existing lazy synchronization, not a raw
DB-only read. Original T/TL Job `b9f55303ad454ccc85df3de83cb114ef` remains readable.
Its 246-byte equity receipt was downloaded through the authenticated 7997 data
plane and matches catalog SHA-256 `26c499846e9e7389937bdaa48a8cff0f3e77141d4fc5ed402c296eebd73ee213`.
No new production replay, numerical comparison or actual trade was executed.

The real browser completed organization sign-in and opened the React Test workbench
at `/app`, showing existing server Jobs. The 1057×736 screenshot was inspected;
no framework overlay or console warning/error was observed. This is a release
smoke check, not all-page/mobile design acceptance. Broader UI work remains pending.

## Execution update is not complete

The existing `remote-main-compute` worker and Data I/O were first updated by image
only. Strict image/descriptor validation correctly rejected the old deployment
reference; both services were restored. A candidate descriptor with the same node,
Manager, sources and permissions and only a new deployment revision passed a
non-worker import check. Versioned descriptor binding was then checked against the
rendered Compose configuration, preserving the original resource limits, mounts,
identity, settings and queue ACL. The subsequent real worker startup reached AMQP
but RabbitMQ correctly refused the new version-specific queue for `tr-public-node`:

`factortester.jobs.node-a2415d225a536f6687e2e3c7a9fdeb65602bf85c6dd6a133053168da56c89601.8000`

This is an existing permission boundary, not an authentication defect. No ACL was
changed and no alternate queue or principal was used. The execution components
were rolled back to `823a4a67c3e417ecaf4b6f3574d2035ea68880d7`; final inspection
confirmed running, zero restarts/OOM and a ready worker. Manager and databases are
healthy. The two existing image-revision guard tests passed. Preserve the failed
startup evidence; do not label this a fully aligned execution deployment.

A private reviewable proposal appends only that exact new queue to the existing
configure/write/read patterns in vhost `/`, retaining all old patterns for rollback.
It creates no user, password, exchange permission or other queue/vhost access.
Applying it requires separate explicit permission-change authorization. On approval,
recheck the original policy hash, apply the precise addition, repeat the already
prepared versioned image/descriptor switch, require actual worker-ready evidence,
and verify existing-owner Manager heartbeat/readback. If this fails, restore the
old policy and execution configuration. Never weaken the image, owner or node checks.

## Storage and retained evidence

The separately recorded failed-build cleanup reclaimed 1,584,836,608 bytes without
removing old caches or running/rollback images. After the successful build, bounded
BuildKit GC left no cache records from this run; seven older records remain.
Final root free space was 14,577,000,448 bytes, below the next 15 GiB build-admission
threshold. No more build should start at this capacity. The pending node retry
reuses the already verified image and needs no wheel build or image download.
Application/rollback images, databases, source snapshots and evidence are retained.
The adjacent JSON indexes raw local receipts and the private exact ACL proposal;
no credentials or private equity data are committed here.
