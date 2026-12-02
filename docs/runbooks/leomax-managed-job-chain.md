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
