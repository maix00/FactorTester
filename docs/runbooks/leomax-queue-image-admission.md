# LeoMax queue/identity image admission

The real-factor probe now passed on Linux. The independently checked
[receipt](../audits/443-leomax-real-factor-verified-2026-12-02.json) covers two
Rust factor modes, not broker delivery, authenticated Job submission, report
storage, container restart durability or trading. It retains the original
4 GiB accounting baseline. The latest observed peak leaves 1,760,402,485 bytes
after the original 256 MiB reserve.

The next runnable step acquires only the minimal queue/identity images. It does
not start a service or create a network/volume/port. Do not run the old five-
service fixture or rebuild the native runtime. The script is stdlib-only and
uses the already sealed bundle's validated Docker Desktop/accounting helpers.

## Qualified image inputs

| Role | Immutable Linux amd64 manifest | Compressed bytes | Unpacked bytes |
| --- | --- | ---: | ---: |
| RabbitMQ | `rabbitmq@sha256:9cfb7e92ae7d296aec4d1ae799e431209f7ed57d55f9c929d95667d0ccf1c920` | 114,458,903 | 251,482,532 |
| Keycloak | `quay.io/keycloak/keycloak@sha256:3e1ac632e743660017b1e6bb4c3ffc800fd02c82cdd0db858cd03456a98a8dfc` | 265,347,109 | 473,492,033 |

Public registry manifests were read on 2026-12-02; no layers were downloaded on
the Mac. Both unpacked sizes and immutable config IDs were independently
observed in the existing public host's image inventory; no production state or
image bytes are transferred. The manifest config IDs exactly match those
inventory images. Keycloak's mutable `26.8.1` tag currently resolves to another
config, so this stage uses the manifest underlying the already running
installation, not that tag. RabbitMQ remains the existing 3.13 management
distribution for fixture compatibility; no management port will be published.

The conservative new allocation is 1,171,889,441 bytes: both compressed and
unpacked bytes plus 64 MiB transient allowance, without assuming deduplication.
Against the last real-factor sample this leaves another 588,513,044 bytes
above the original reserve. The runner remeasures current cumulative storage
and can refuse if intervening use consumed that headroom. This arithmetic is
admission planning, not a measured pull peak. Docker daemon extraction overhead
is not a container memory/disk quota; continuous sampling and a reserve cannot
provide an atomic filesystem limit.

CouchDB is deliberately not included yet. The current official `couchdb:3`
Linux amd64 candidate manifest is
`sha256:ab6a15465b006104bb3c54c59ea4250ed6534cbc15f4f4ff02c98e6188e7d2eb`,
with 150,819,723 compressed bytes and config
`sha256:c6945b9c3ac6d07e1a490766c83ee48b02577dbe8831973b4d052c163521acb5`.
Its unpacked size has not been established. Do not admit all three based only
on compressed sizes. Queue/Job-state acceptance can precede report-byte storage;
it must not claim CouchDB attachment persistence.

## Execute on LeoMax

Put `admit_leomax_queue_images.py` under
`C:\Users\22805\Acceptance\tr443-queue-images\`. Keep the sealed bundle and
all earlier receipts intact. Locate the exact successful **real-factor**
`result.json` by its SHA-256, not by the newest directory name:

```powershell
$base = 'C:\Users\22805\Acceptance'
$script = Join-Path $base 'tr443-queue-images\admit_leomax_queue_images.py'
$matches = @(Get-ChildItem $base -Recurse -Filter result.json -File | Where-Object {
  (Get-FileHash $_.FullName -Algorithm SHA256).Hash -eq '1ade2ce8bff528b44e24ae4541bfc7c260151e8bae68898a07b9fd54b2ad470c'
})
if ($matches.Count -ne 1) { throw 'Select the exact successful real-factor receipt explicitly' }
python -I -X utf8 $script --bundle-root "$base\tr443-phase1-43acf16a" --factor-result $matches[0].FullName
if ($LASTEXITCODE -ne 0) { throw 'Image admission failed; preserve its receipt' }
python -I -X utf8 $script --bundle-root "$base\tr443-phase1-43acf16a" --factor-result $matches[0].FullName --pull
```

The first command performs admission only, using a temporary existing-image
32 MiB/0.1 CPU/no-network monitor. The second performs one pull at a time by
digest, with a ten-minute timeout per image. Every sample counts all Acceptance
files against original Docker free space; the triggering failure sample is
retained. It refuses a remote Docker endpoint, an unexpected host/platform,
existing containers, modified sealed files, wrong factor receipt or insufficient
headroom. The immutable manifest, config, OS/architecture and RootFS diff IDs
must match. The reported size must match the verified metric for that store.

Return the new `tr443-queue-images-*/result.json` and any failed pull log. The
runner removes only its own monitor. It leaves acquired/partial image state
accounted for, never prunes images, never resets the baseline, and never starts
Keycloak/RabbitMQ or a worker. A pull client being terminated does not prove
daemon-side extraction ceased instantly; preserve failure evidence and remeasure
before any retry.

## Resume after the Docker 29 store-metric rejection

The actual RabbitMQ pull succeeded, but the first runner rejected its inspect
result. Raw failure receipt SHA-256:
`db017cb9cf5d908e547894feb432b599c5a6bc3e65b0c59022f12e85e6866076`;
pull-log SHA-256:
`57a85b31341d7c3dac035dbb7ea9fba49fb95213e874a0e8e276f6eefdf568f2`.
The observed cumulative disk peak was 2,655,009,668 bytes, below the unchanged
limit/reserve. No service was started.

Docker Desktop 29.7.2's containerd image store returns the manifest digest as
this image's ID and 114,471,774 as its Size. This is **exactly** the sum of the
pinned manifest's 2,888 bytes, its SHA-verified config's 9,983 bytes, and its
114,458,903 compressed layer bytes. The earlier 251,482,532 value was the
classic store's unpacked virtual size; it is not a portable inspect metric.
[Docker documents distinct containerd storage behavior](https://docs.docker.com/engine/storage/containerd/),
and the [OCI manifest contract](https://github.com/opencontainers/image-spec/blob/main/manifest.md)
binds the config and layer descriptors.

The revised single-file runner fetches only bounded public HTTPS manifest/config
metadata by the fixed digests, verifies both raw SHA-256 values and declared
sizes, then compares the daemon's ordered RootFS diff IDs with that config.
It requires an exact immutable RepoDigest; a tag is insufficient. Classic IDs
must equal the config digest and their known virtual size. Manifest IDs must
equal the manifest digest and the verified sum of its content-blob sizes;
any exposed Descriptor digest/size must also match. It records that metric
explicitly, rather than treating it as unpacked allocation. Filesystem sampling
against the original baseline remains the actual disk-admission measurement.

Replace only `admit_leomax_queue_images.py` outside the sealed bundle and repeat
the same two commands. Existing RabbitMQ is cryptographically checked and
reused; it is not pulled again. Only missing Keycloak is considered for pulling.
Keep the original success/failure receipts, all acquired bytes and the 4 GiB
baseline. Config/manifest bytes are metadata, not a native rebuild or layer
export. No service or production registration is introduced by this patch.

## Subsequent acceptance boundary

After the actual image receipt, use the existing disposable fixture realm and
canonical dispatch stack: queue-specific broker publisher confirms, worker
claim/deduplication, real principal binding, persisted Job summary, then stop
and reopen the owning Job-state process to read back the same refs. Do not
manufacture broker confirmation by invoking DispatchWorker directly or bypass
the Job owner check. Existing `JobRepository.create` requires a verified owner
or previously established issuer/subject identity; an unauthenticated synthetic
Job is not an authenticated scheduling test.

Use a broker-owned network namespace with `--network=none`; other fixture
services join only that namespace. No host ports, production endpoints or node
registration. Keep original per-service limits and total 5808 MiB from the
[phase-2 runbook](leomax-private-fixture-phase2.md). CouchDB readback must later
verify actual stored attachment hashes across a store restart and use the
ordinary report authorization path; a SQLite Job summary cannot replace it.

Full T/TL trading remains separate: two physical files now prove settlement
column presence, not valid settlement values/timing. Check finite daily values,
trading-day/session semantics and availability, historical contract lifecycle,
fee/margin/price-limit rules, full physical coverage across actual rolls, and
real-time Rust adjustment in both calculation policies. The 30-minute window
does not cross a roll or settlement and its public metadata seed is not a
complete historical trading-rule database. Do not substitute continuous prices
for executable contracts or today's rules for historical facts.
