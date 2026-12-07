# LeoMax isolated Linux execution acceptance

This is a prepared run plan, not permission to start containers, pull images,
install software, register a production node or change grants. The current
review ran only local code/tests and an offline image-admission dry run.

## Confirmed host facts and image gate

The operator independently confirmed Docker Desktop's Linux engine 29.7.2,
24 CPUs, MemTotal=16,466,497,536 bytes, overlayfs and docker-desktop on WSL2.
There are no containers. Existing images are a 2.09 GB Manager image tagged
latest, a 22.9 MB WireGuard image and alpine/git. Do not start the Manager or
WireGuard image. These inventory facts do not establish the Manager image's
revision, platform-specific native binary or compatibility with #443.

The offline planner reads the chosen checkout's actual HEAD, Alpha/Nautilus
gitlinks, composition Cargo.lock and public Python dependency profile. It
does not hard-code an upstream release number. Current vendor pins are Alpha
1e88eda062556fbb415c253bf5ecc0d863088569 and Nautilus
850675772f632ceeb7f81dd7a42f645bff72e270. Regenerate the plan after source changes.

~~~bash
python -m tests.benchmarks.plan_linux_execution_acceptance
~~~

For a candidate already present on LeoMax, capture exactly one image's metadata
to an owner-only fixture directory; this inspects locally and does not pull or
start it. Do not return full image environment values in chat.

~~~bash
umask 077
docker image inspect "$TR_CANDIDATE_IMAGE" > "$TR_FIXTURE_ROOT/image-inspect.json"
python -m tests.benchmarks.plan_linux_execution_acceptance \
  --image-inspect "$TR_FIXTURE_ROOT/image-inspect.json" \
  --receipt "$TR_FIXTURE_ROOT/runtime-receipt.json" > "$TR_FIXTURE_ROOT/plan.json"
~~~

The runtime receipt must come from the actual trusted Linux build/distribution.
It records image_id, source_revision, alpha_revision, nautilus_revision,
composition_lock_sha256, requirements_sha256, platform=linux/amd64,
python_abi=cp314 and the actual extension_sha256. Desired planner values are
comparison inputs, not a receipt that may be filled in by assertion.
Admission requires an immutable image ID, matching labels and receipt, and no
baked connection/credential environment. Package version equality is insufficient.
The receipt remains a build claim until the offline container probe checks the
actual binary hash and image source receipt. No qualified Linux image or native
receipt has yet been supplied in this review; admission currently stays false.

## Image preparation, without repeated native builds

The subsequent actual cache audit found the exact current Linux build
96d4197085f5ab3892f5544258286af1c357bb8442cc598b0d562426576f20ab.
Both retained checksums pass, its ELF64 binaries target x86_64, and all 56
Nautilus Python facade files equal the pinned source. The two wheels total
57,793,896 bytes and unpack to 181,840,124 bytes. See
[the measured cache evidence](../audits/443-linux-native-cache-match-2026-12-02.json).
No Rust compilation is needed for these exact inputs. They require CPython
3.14 and the Nautilus wheel declares manylinux_2_39; check the receiving glibc.
This qualifies wheel inputs, not a running image or successful Linux replay.

An independent image can now use
tests/benchmarks/fixtures/worker-runtime.Dockerfile directly, rather than using
the existing Manager/WireGuard image as a service. Its pinned Python base,
execution dependency subset, prebuilt wheel contexts and Python entrypoint
exclude their service launchers and native compilation. The dependency profile
is worker-runtime-requirements.txt; pass that file through the planner's
--requirements-profile option when checking its image receipt. Its Dockerfile
has no networked RUN, compiler or Agent-tool installation. No image was built.

Prefer an existing matching Linux amd64 runtime from a trusted dedicated builder.
After transfer authorization, stream docker image save/load directly over the
established authorized channel, or use one archive whose byte hash is verified
before load. Verify the received immutable image ID, native binary hash and
receipt. Do not stage another multi-GiB archive on this Mac. A registry transfer
requires its separately approved network/download step; this plan does not pull.

If the runtime qualifies but lacks test helpers/pytest, the small overlay is
tests/benchmarks/fixtures/execution-runtime.Dockerfile. It only adds Python test
code and pytest==9.0.3 plus its dependencies from reviewed, hash-listed local
wheels. Its RUN step has network=none and pip --no-index, and it does not build
Alpha/Nautilus. The Dockerfile-specific ignore file includes only test Python
sources, excluding market data, .artifacts, vendor checkouts and Git objects.
The resulting image's immutable ID must be recorded in a new distribution
receipt; its inherited native binary hash must remain unchanged.

An authorized future build uses the repository root as context and an already
bounded builder with access to the qualified base image:

~~~bash
docker buildx build --builder "$TR_ACCEPTANCE_BUILDER" --pull=false --network=none \
  --file tests/benchmarks/fixtures/execution-runtime.Dockerfile \
  --build-arg BASE_IMAGE="$TR_QUALIFIED_BASE" \
  --build-context acceptance-wheels="$TR_REVIEWED_TEST_WHEELS" \
  --tag "traderesearch-execution-acceptance:$TR_SOURCE_REVISION" --load .
~~~

Confirm how the chosen builder accesses that base before running: a separate
docker-container BuildKit daemon does not automatically share Docker Engine's
local image store. Use its already approved, digest-pinned base source; do not
silently fall back to a registry pull. The repository's bounded builder helper
documents CPU/memory options and cache checks. Creating/bootstraping a builder
is itself a future container-start operation. The overlay build was inspected
and contract-tested, not executed in this review.

If no qualified native runtime exists, first reuse checksum-verified wheels via
scripts/server/build_nautilus_linux_wheel.sh. Its default incremental-only mode
must remain enabled until the actual Linux cache is inspected. A cold build is
not authorized by this plan. The current Linux builder defaults to a 6 GiB
target cache, exceeding the earlier 3 GiB cache budget; any cold-build disk
budget needs explicit review on LeoMax before allocation. Keep one Cargo job,
2 CPUs and a 3 GiB build-memory limit, no extra swap, with capacity checks.
Never compile on the recovered public application host or reuse macOS targets.

The conditional cold-build paragraph does not apply to the exact wheels now
verified above. Pure local preparation also produced a fresh private realm,
separate report/lookup client secrets, CouchDB/bootstrap environment files and
runtime settings through prepare_execution_fixture. A sanitized 24,576-byte
SQLite seed contains only the two T/TL product rows and empty factor-source
tables; no account, Job, private factor source or complete source DB was copied.
The files are outside version control. Realm import and service execution remain
unverified until the authorized isolated run.

## Phase 1: executable, network-free runtime and Data I/O probe

An admitted plan contains probe_command as an argument array. Execute it only
after isolated execution is authorized and admitted_for_offline_probe is true.
It overrides the image entrypoint with Python and uses an immutable image ID,
pull=never, network=none, a read-only root, no capabilities, UID 1000, 2 CPUs,
1 GiB memory with no extra swap, 128 PIDs and a 64 MiB /tmp. Its only host
mounts are test code and the non-secret runtime receipt, both read-only and
readable by that UID. It mounts no Docker socket, production state or credentials.

verify_execution_io first checks Linux amd64/Python 3.14, the real composition
extension hash/API and .deployment-revision. It then starts a separate bounded
producer process, writes only 8,193 synthetic rows in temporary storage, and
checks real SCM_RIGHTS descriptor transfer, read-only access, exact observations
and warm inode reuse. It terminates/joins the producer and removes scratch data.
This does not install pytest, invoke a Manager entrypoint, register a node or
execute a factor/trading strategy. A successful probe is a prerequisite for
worker acceptance, not a substitute for it.

## Phase 2: dedicated worker, identity and persistence fixture

Use the existing tests.benchmarks.verify_native_celery_job verifier, not
deploy/docker/execution-node/compose.yaml: the latter starts persistent node
registration. The verifier starts its own ordinary single-child prefork Celery
worker, submits an isolated Job, validates the terminal result and report bytes,
and removes its unique queue/database. The caller owns fixture service lifetime.

Before any start, review these exact fixture prerequisites:

- Dedicated RabbitMQ, CouchDB and Keycloak images present by inspected immutable
  ID, with their upstream version/provenance recorded. None is confirmed present
  in LeoMax's reported image inventory. No implicit image download is permitted.
- A private fixture network with no published ports or production egress. The
  verifier accepts only localhost service URLs. One viable Docker layout shares
  the dedicated broker's network namespace with fixture CouchDB, Keycloak and
  the controller; all listeners then use that namespace's loopback. Distinct
  containers still have separate memory cgroups. No host network is required.
- A fresh Keycloak fixture realm with user alice and its exact UUID, a report
  resource-server client with uma_protection, and a separate owner-lookup client
  with the required user-read roles. The credentials-file schema is documented
  in [the worker runbook](nautilus-celery-worker.md). Secrets are fixture-only,
  owner-readable files. The node-transport realm generated by
  prepare_node_oidc_fixture is **not** this report-publication fixture and must
  not be substituted. Realm/bootstrap creation is still to be done and validated
  in the isolated environment; this review did not create it.
- Reviewed read-only T/TL Bundle data, exact file hashes, required exchange-rule
  inputs and a sanitized fixture metadata DB containing only required public
  product/factor metadata. Do not mount a production or personal SQLite DB.
  Runtime .settings must point to /data and that fixture DB. Preserve the source
  identities; the four historical API projections are not replacement metadata.
- Shared fixture-only state/cache/socket mounts for the separate Data I/O
  producer and controller. Use the same Linux paths/storage domain in both.
  Set TMPDIR to an existing shared /acceptance/tmp so staged input paths are
  visible to the producer; restrict its allowed roots to the reviewed /data and
  /acceptance paths. Confirm ownership and cache scope before the first Job.

Use the following caps, with restart disabled and fixture logs bounded:

| Process/container | CPU ceiling | Memory and memswap ceiling |
| --- | --- | --- |
| Controller plus one prefork worker | 2 | 2048 MiB |
| Data I/O producer | 2 | 1024 MiB |
| RabbitMQ | 1 | 512 MiB |
| CouchDB | 1 | 1024 MiB |
| Keycloak with disposable H2 store | 2 | 1200 MiB |

Total declared runtime memory is 5808 MiB; the phase-1 probe is removed first.
The reported 15.3 GiB MemTotal is capacity, not proof of free memory. Measure
MemAvailable and disk headroom before starting. Set memory-swap equal to memory,
verify cgroup v2 limits/OOM counters, and account separately for file/page cache,
images and state. Full-window cache/source sizes must be measured before copying;
do not reserve or download guessed multi-GiB artifacts.

Run the controller image with --entrypoint python, --pull=never, --cpus=2,
--memory=2g, --memory-swap=2g and no additional capabilities or Docker socket.
It joins only the reviewed fixture broker namespace and reviewed mounts. First
invoke the small-window command in the worker runbook, including
--data-io-socket /data-io/data.sock --cgroup-memory-mib 2048. Save its terminal
worker identity, complete attachment hashes and cgroup receipt. No acceptance
step should replace a missing source or failed identity binding with an empty
successful report.

Only after the small fixture passes, run fresh controller cgroups/output roots
for both modes with these existing verifier arguments:

~~~text
--t-tl-window 2024-01-01T00:00:00Z 2026-05-28T00:00:00Z
--family-mode threshold-quantile --diagnostic-only
--minimum-bars 1151700 --minimum-orders 148278
--data-io-socket /data-io/data.sock --cgroup-memory-mib 2048
--factor-mode incremental
~~~

Set TR_MAX_INPUT_BARS=2000000. The second run uses --factor-mode precomputed
and --compare-receipt pointing to the first saved receipt. Supply the existing
required --root, --broker, --couch-url and --credentials-file fixture parameters.
The diagnostic does not establish formal warmup/performance or historical
trade-by-trade equivalence. Do not raise the memory cap to hide a failed run.
Check OOM/swap, Bar counts, source/order/fill/equity digests and CouchDB hashes,
then stop/remove only named fixture services and scratch artifacts; retain the
compact receipts. Never use prune or start the old Manager/WireGuard stack.

## Authorized phase-1 execution: sealed 2026-12-02 bundle

The user authorized necessary downloads, transfer, a new execution-only image
build and isolated container starts on LeoMax, with 4 GiB additional disk and
5808 MiB total runtime memory. Production connections, formal registration,
network changes and the old Manager/WireGuard services remain excluded.

The sealed source revision is `d91314c497b3499a5149d741079815fe19147b99`.
The archive is `.artifacts/acceptance/443-leomax-phase1-2026-12-02.tar`:
272353280 bytes, SHA-256
`264a05594d544b67374aec26fd1447fd6d8c5d89d7588026c87792e0f58b9ead`.
It contains two verified native wheels (57793896 bytes), 55 Linux Python wheels
(191429795 bytes), committed allowlisted source and a sanitized T/TL metadata
seed. Each downloaded wheel matches the official PyPI digest; Linux dependency
closure was checked. PyYAML 6.0.3 replaces 6.0.2 only in this acceptance profile
because the latter has no required CPython 3.14 Linux binary. No Rust rebuild or
production requirements change occurred.

Transfer the archive through the existing authorized device channel. On LeoMax,
set `$archive` to its actual received path and run this PowerShell block using
existing native Windows Python. No WSL command or extra Python package is needed:

```powershell
$archive = 'C:\Acceptance\443-leomax-phase1-2026-12-02.tar'
$expected = '264a05594d544b67374aec26fd1447fd6d8c5d89d7588026c87792e0f58b9ead'
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ne $expected) {
    throw 'Archive checksum mismatch'
}
$root = Join-Path (Split-Path $archive) ('tr443-phase1-' + [Guid]::NewGuid().ToString('N').Substring(0,8))
New-Item -ItemType Directory -Path $root -ErrorAction Stop | Out-Null
tar -xf $archive -C $root
if ($LASTEXITCODE -ne 0) { throw 'Archive extraction failed' }
python -I -X utf8 "$root\source\tests\benchmarks\run_leomax_phase1.py" --bundle-root $root --archive $archive --expected-machine LeoMax
if ($LASTEXITCODE -ne 0) { throw 'Phase1 failed; preserve result.json and logs' }
```

The runner refuses remote Docker contexts, endpoint overrides, a different host,
non-Linux/amd64 Docker or an existing container workload. Do not bypass a device
permission denial. It pulls the official BuildKit image, records its immutable
ID, and builds a separate execution image from the pinned Python base. All pip
inputs are offline; no production address or registration is used. A fresh own
builder is limited to 2 CPU/2 GiB, then removed before the 2 CPU/1 GiB probe.
The tiny own storage monitor uses 32 MiB and no network. Every Docker call after
context admission pins that context explicitly.

Storage checks charge the archive, extracted inputs, output and sampled Docker
filesystem growth against 4 GiB, stopping with a 256 MiB reserve. Sampling is a
guard with headroom, not a hard filesystem quota. Do not raise the limit after a
failure without reviewing the recorded charge. Cleanup removes only owned
containers and builder; the resulting execution image and compact receipts are
retained for phase 2. No global prune or existing image deletion is performed.

Preserve the printed sibling `tr443-phase1-result-*/result.json`, `phase1.json`
and logs. They record actual image IDs, inspected limits, cgroup peak/OOM/swap,
native extension identity and cross-process data I/O results. A successful
phase 1 verifies native loading and synthetic descriptor transport, not factor
or historical T/TL execution. Private market data and services are a subsequent
phase; do not improvise missing source bindings.

Local verification: the sealed bundle dry run passed without Docker access;
the normal affected pre-commit hook passed 273 tests. An earlier accidentally
selected full-suite run was interrupted with 583 passed and six failures
(five workbook-fixture cases and one untriaged optional workspace case). No
full-suite pass is claimed. See the machine-readable
[transfer receipt](../audits/443-leomax-phase1-transfer-2026-12-02.json).

This Mac has no exposed LeoMax execution/transfer endpoint. No Linux image has
yet been built or run here; actual phase-1 status and runtime image ID remain
pending execution on LeoMax. WSL/Docker availability is already confirmed and
must not be requested again.
