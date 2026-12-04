# LeoMax: isolated normal Manager Job and central read-back

This is the next whole-chain acceptance, not production enrollment. Reuse the
four already admitted immutable images. No image pull/build, native rebuild,
external network, published port, production registration, real trading or private
market copy. The only source is a six-row synthetic typed numeric bundle.

The phase runs a real isolated Keycloak realm and normal internal organization /
Manager binding, not public-server admission. Its confidential service identity
has only its own UMA resource protection role. A separate directory client has
`view-users`, `query-users`, `query-groups`; neither has realm-admin. Admin-owned
identity attributes and claim mappers use the platform contract. This verifies a
service identity, not human/browser login, device consent or revocation.

The runtime starts the actual Manager Handler and ordinary fixed backend via
`ManagerState.start`. It creates an editable workspace and configuration through
HTTP, submits normal `/api/runs`, and uses the standard planner/outbox/Celery
prefork worker. No direct Job insertion, dispatcher handler invocation, identity
stub, `g` injection or permission override substitutes for that chain. The
selected output is factor-series data; no TrialPlan is required.

With central authority configured, retained output ledger hashes and the actual
frozen Keycloak subject/issuer bind the immutable CouchDB report before terminal
success. After success the worker and planner stop. The local output directory is
moved, without copying or deleting it, into this phase's evidence directory. The
host then restarts only this phase's private CouchDB using the same owned data
bind. A new process obtains a new real token and reads document, attachment list
and every selected blob through the normal Manager and backend authorization
routes. The immutable manifest and bytes must match the frozen ledger. Earlier
separate AMQP/Keycloak/image passes are prerequisites, never whole-chain proof.

## Resources and storage admission

| Role | Memory MiB | CPU | Writable storage |
|---|---:|---:|---|
| Keycloak | 2560 | 0.75 | 1 GiB executable tmpfs for pristine distribution augmentation |
| RabbitMQ | 512 | 0.25 | bounded, measured account-owned data/log tmpfs |
| CouchDB | 512 | 0.25 | private data bind; 2 MiB owned config tmpfs; nofile 65536 |
| Manager/backend/worker/reader | 2048 | 0.65 | own shared-cache state and 64 MiB /tmp |
| Disk monitor | 32 | 0.10 | none |
| Total | 5664 | 2.00 | no swap, below original 5808 MiB |

All roots stay readonly. Keycloak is the `network=none` namespace anchor; other
services share only that namespace. The host verifies actual effective limits,
immutable image identity and binds before starting each container. Service
UID/GID are measured from the pinned images using a separate non-root, 32 MiB
lookup container before the graph starts. No UID is inferred from another tag.

CouchDB's stock VM arguments are retained except owned node/cookie/scheduler
settings. A per-run cookie remains in private state and is redacted from logs.
The dummy backend admin protects a new phase-owned database with `_security`;
no original database is altered. Database creation is not a migration.

The original Docker free baseline remains 1,020,757,929,984 bytes and original
local input charge remains 540,163,880. The verified Couch image receipt SHA256
`6f2a7ab64495fb601f866789f5366f578f039a270b361512b0e0929e5b583794`
records cumulative peak 3,877,536,386 bytes. Of the original 4 GiB cap,
417,430,910 bytes remain; retaining the original 256 MiB reserve leaves
148,995,454 bytes before this new packet. This is not a new baseline.

The approximately 13 MiB tracked source snapshot and its compressed archive both
count. Native/vendor binaries, Git history, market data and `.env` files are not
transferred. Host preflight scans the entire original Acceptance root, checks
actual Docker and Windows free space, retains the historical peak and admits an
additional 64 MiB prospective allowance. Owned state/log files may not exceed
32 MiB. Failure to fit stops the phase without pulling/building or raising the
cap. Container logs are also bounded to 1 MiB per container. Actual measurements
supersede estimates; each failed run remains counted and preserved.

## Seal and execute

On the clean #443 checkout, using the documented GTHT environment:

```sh
python -m tests.benchmarks.package_leomax_managed_job --output /absolute/fresh/packet
```

Transfer only the resulting `.tar.gz`, independently verify its printed SHA256,
and extract into a fresh directory under the existing Windows Acceptance root.
Keep the archive outside that directory as a counted sibling. Start with
`python -B` so sibling imports cannot create `__pycache__` before verification.
Do not copy new runner patches into a sealed packet, ignore extra files or
overwrite a prior packet. Move accidental archives/bytecode to another counted
sibling directory and retain them. The run requires the exact original
bundle and the two original raw admission receipts already present on LeoMax:

```powershell
python -B .\run_leomax_managed_job.py `
  --bundle-root C:\Users\22805\Acceptance\tr443-phase1-43acf16a `
  --image-admission C:\Users\22805\Acceptance\tr443-queue-images-7349d30c\result.json `
  --couch-admission <actual-couch-image-admission-result.json> `
  --expected-manifest-sha256 <independently-verified-printed-manifest-sha256>
```

The existing daemon must be dedicated and contain no containers. The runner
checks the local Docker context, sealed original inputs, all image admission
manifest/config/rootfs identities and native dependency labels before starting.
It never uses the old Manager or WireGuard images. A failure is not a request to
change any production topology, permission, cap or image.

Retain the printed `tr443-managed-job-*/result.json`, `managed-job.json`, progress,
producer/reader receipts, service logs and private CouchDB/output evidence. The
runner removes only its own containers, checks cleanup, and records each stage.
Actual Linux execution is pending until a raw successful result is returned.
This phase does not certify PostgreSQL control state, production Manager version,
production data migration, complete T/TL trading replay or any live account.


## Receipt-contract runner patch (2026-12-02)

The actual immutable queue admission producer emits `status=images-verified`,
`operation=queue-image-admission-only`; Couch emits `image-verified`,
`couchdb-image-admission-only`. The original v2 host runner incorrectly expected
queue status `passed`. The checksum-identical original raw receipts reproduce
that pre-container error locally and are now regression fixtures. Do not edit
those receipts or treat a dry-run admission as verified.

Use the source-only runner patch in a fresh sibling directory, keeping the entire
v2 source packet and its manifest unchanged. Its generated `RUN.md` supplies the
exact new runner hash, old packet manifest hash and commands. The new
`--packet-root` explicitly reuses v2; an independently supplied
`--expected-runner-sha256` is mandatory for a sibling patch. The runner verifies
all old packet files and original receipts before importing packet helpers.
Bytecode is also disabled at entry, before any such import, even without `-B`.

First execute the generated command with `--preflight-only`. It verifies source
and real producer receipt contracts, preserves original baseline/peak, prints
`inputs-verified`, and performs no Docker operation. Then run without that flag.
The normal full run still inspects admitted images and all effective container
limits, and applies the unchanged cumulative budget and isolation checks. No
application source, native wheel or image needs to be resent or rebuilt.

## Isolated service startup correction (2026-12-03)

The preserved raw failure receipt SHA256
`50fcff4b693e7e69bc588c43f8626137b3c91d861cdc7955e724f27a8ea19ced`
records removed owned containers, no production registration/orders, and cumulative
peak 3,894,350,006 bytes. Keycloak rejected removing its built-in email attribute;
the fixture now retains username/email/firstName/lastName with optional contact
fields and keeps all platform ownership claims admin-owned. Client scopes,
organization/Manager binding, live issuer/audience checks and UMA owner policy
are unchanged. See [Keycloak user profiles](https://www.keycloak.org/docs/latest/server_admin/#_user-profile).

CouchDB's `n` and `q` belong in `[cluster]`, not `[couchdb]`; see the official
[cluster configuration](https://docs.couchdb.org/en/stable/config/cluster.html)
and [single-node setup](https://docs.couchdb.org/en/stable/setup/single-node.html).
The owned fixture uses single_node=true, cluster n=1/q=1. The authenticated probe
reads effective configuration, creates/verifies `_users`, `_replicator`,
`_global_changes` and the fresh acceptance DB with n=1/q=1, then installs the
same private database membership. Existing system DBs are checked after 412;
reusing an acceptance DB is still an error. No authentication is disabled.

Use `package_leomax_service_fix` to seal only the four acceptance drivers and
generated realm, together with exact `RUN.md` commands. Place the archive and its
fresh extracted directory as separate counted siblings of v2. Do not overwrite
v2, prior runner patches, failed state or receipts. `--service-patch-root` and its
independently verified manifest select the small readonly delta. Original v2
source and all file hashes are still verified. Keycloak mounts the revised realm;
the runtime mounts the delta readonly at `/shared-cache/service-patch`, a directory
precreated beneath the owned state bind, so readonly root needs no new mountpoint.
Producer and independent reader use the same reviewed fixture. Server and native
code stay in v2/the admitted image. No production service/configuration is touched.

`--previous-result` requires that exact raw failure and carries its peak forward.
The original 4GiB baseline, 256MiB reserve, 5808MiB memory authorization, no swap,
namespace isolation and effective-limit inspection are unchanged. After the
recorded peak and reserve, 132,181,834 bytes remain before this delta; actual
whole-Acceptance accounting plus the existing 64MiB prospective allowance decides
admission. This is not an increased cap or new baseline. First run the generated
`python -B ... --preflight-only` command, then the full command. Local tests and
static configuration checks are not successful Linux service or E2E evidence.

## Published backend and selected Job-list readiness (2026-12-03)

The next raw failed result SHA256
`c1d1961563839d83e4db5bb28ed034b748b051481878cbe182826efc8250875a`
actually passed Keycloak identity, authenticated AMQP, all four single-node DBs,
and internal Manager admission/source offers. No Job was submitted. It reports
HTTP400 at `/api/jobs`, zero orders/registration, removed owned containers,
550,649,856-byte runtime memory peak and zero OOM. Its cumulative disk peak is
3,895,239,150 bytes; the revised patch requires this exact receipt and inherits
that peak. After the original reserve, 131,292,690 bytes remain before this small
delta. Earlier receipt/archive/state stays retained and counted.

Code contract: `local` is a supported alias for this Manager; it is not evidence
of a wrong or missing production registration. `ManagerState.start` reports the
spawned child, whereas fixed `service_ports()` publishes its port only after TCP
listening. Manager-owned authoring/source APIs can return200 before that happens.
The normal selected `/api/jobs` route returns400 if the requested local port is
not yet published. A local HTTP route test with a real delayed TCP listener
reproduces this400 and then200 after publication. Its identity/gateway use the
existing unit seams; this is not new live OIDC/E2E evidence. Because the original
response body was not retained, the exact branch causing that old400 remains
unconfirmed.

The probe now authenticates `/api/jobs/ports`, waits within a bounded deadline
for8000 while checking that the backend child remains alive, then reads the
normal selected Job list with `server_id=isolated-manager&scope=mine`. The actual
Manager is constructed with that ID and the verified reciprocal organization
binding. Run/detail/report requests use the same explicit ID. No target,
permission or registration is invented. A narrowly classified disappearing-port
400 may retry within the same readiness deadline; other400 responses fail.

HTTP errors read at most4097 bytes for classification, close the response, and
retain only status, method, path without query, finite error category, format and
oversize flag. Unknown JSON/text bodies are never retained. Main/independent
reader errors carry the fixed operation phase and the same safe metadata.
The generated service-delta `RUN.md` discovers the latest SHA-exact failed receipt
and provides preflight/full commands. Source/native/images, auth and resource
limits remain unchanged. Whole-chain Job success still requires a new Linux run.
