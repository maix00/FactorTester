# TradeResearch public release preflight

The user authorized normal publication, deployment and acceptance on the existing
public server on 2026-12-02. This preflight performed bounded SSH/Docker reads
between approximately 15:12 and 15:21 Asia/Taipei. It did not activate a release,
start a worker, register a node, alter configuration, access account credentials,
or run production research/trading workloads. LeoMax remains isolated.

## Version evidence

The clean #443 checkout was `9becc68479d5eb6cd7af9d6e4cb173c94e02995b`.
After fetching origin, feat was `12524360c27089166ecf8e83be72a830ec5eccdb`
and main was `a69d6bbaa7bfc4893da8199578ce0772b06da23d`.
Main contains feat. #443 was 1,175 commits ahead of feat with none behind;
that history is not an automatically approved release candidate.

Authenticated host reads confirmed:

| Role | Image revision | State | Restarts | Limit |
| --- | --- | --- | --- | --- |
| Manager | `a69d6bbaa7bfc4893da8199578ce0772b06da23d` | running, healthy | 0 | 3 GiB |
| Worker | `823a4a67c3e417ecaf4b6f3574d2035ea68880d7` | running; no Docker healthcheck | 1 | 1 GiB |
| Data I/O | `823a4a67c3e417ecaf4b6f3574d2035ea68880d7` | running, healthy | 0 | 512 MiB |
| CouchDB | image `sha256:971687e2c73177902ee7f561c7990ba494e83827d103969ae8bde842890f5946` | running, healthy | 0 | 1 GiB |

Each application container's `.deployment-revision` agrees with its image
revision label. Manager already runs current origin/main. Comparing the worker
revision against origin/main yields no differences in `server/jobs/dispatch`,
`server/services/nautilus_bridge`, `deploy/docker/execution-node`, `shared`, or
`sources`. Both revisions pin Alpha `78008d830a1e54aef4cdee06507fa3b3a0101586`
and Nautilus `fd9b4e1ea467e3e344ff06416bc1ca12505424f7`.

This supports retaining the running images rather than replacing the worker
merely to equalize revision strings. It is not complete API/queue compatibility
acceptance: main also contains Manager, report storage/versioning and product
projection changes outside those compared directories. The previously observed
heartbeat startup race remains absent from main; see the
[reboot review](443-public-reboot-review-2026-12-02.md). No new reboot occurred.

## Capacity and activation boundaries

One host sample reported 11,173,871,616 free bytes on both `/` and the release
directory (approximately 10.4 GiB), 5,093,952 KiB MemAvailable, and 2,097,148 KiB
SwapFree. A subsequent Docker stats sample showed Manager 624.5 MiB, worker
150.2 MiB, Data I/O 17.17 MiB and CouchDB 114.2 MiB. These are idle/post-recovery
samples, not workload peaks or a performance acceptance run.

The current build capacity policy reserves 10 GiB plus 5 GiB for a new build,
plus any dependency snapshot. Therefore a new build on the observed filesystem
cannot be admitted under those defaults. This was a static comparison with the
observed free space, not execution of the production build. The prepared-image
reuse path should be preferred when a verified matching candidate exists; do
not lower the reserve, reset the baseline, or broadly prune Docker data.

The control PostgreSQL container `5af8b8585f2b` was exited with code 255,
OOMKilled=false, finished `2026-12-02T02:52:33.357118429Z`. This alone does not
establish its current authority or the cause of its exit. The activation script
still requires a control container identity/table count before backup and
cutover. A future activation must first resolve that operational dependency;
do not start an old database simply to satisfy the script.

The current activation path creates a backup and restricted pre-change env
copy and installs an error/interrupt rollback trap. Their existence in source
is not proof of a fresh usable backup. Before an actual cutover, obtain an
authorized active-Job check, verify the specific backup and rollback image,
confirm storage authority/compatibility, and verify business reads/writes after
activation. No such cutover or fresh backup was needed for this preflight.

## Local regression repair

The preparation/no-op focused suite initially reported ten passes and one
failure. The prepare fixture omitted the dependency identity and the real
`public_prebuilt_image.py` introduced by the image-reuse gate. Production was
not changed to bypass the gate. The repaired fixture exercises missing,
matching and mismatched prepared images through the actual helper: only a
missing image builds; a matching immutable image runs the isolated document
startup probe; a mismatch fails before build or activation. All branches keep
the live env and database untouched.

The focused suite then passed 13 tests; the normal commit hook passed all four
preparation tests. Commit: `bf868b978`.

## Result

No Manager redeployment is needed to publish current main: it is already
running. The #443 migration and LeoMax real-factor execution remain separate
unfinished acceptance work. The bounded cache-root retry package is ready in
the [real-factor runbook](../runbooks/leomax-real-factor-probe.md); no successful
Linux factor receipt has yet been received. This preflight does not promote
that pending result to a production qualification.
