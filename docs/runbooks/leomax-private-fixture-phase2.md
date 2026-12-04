# LeoMax private fixture, phase 2

Current entry point after the actual real-factor pass is the bounded
[queue/identity image admission](leomax-queue-image-admission.md). The preparation
commands below describe the earlier fixture layout; do not start all services
or use the original failed build receipt as a successful runtime receipt.

Run only after the already-running phase 1 succeeds. Do not repeat phase 1 or
transfer wheels again. The current patch uses the admitted image by immutable
ID from its successful exact-source receipt. It creates only a private Linux
volume and a short-lived, offline 1 CPU/128 MiB preparation container. Fresh
Keycloak/CouchDB secrets are generated inside that volume, never copied from
Mac or production. Its metadata seed is the already-transferred allowlisted
24 KiB T/TL seed. No service or worker is started by initialization.

Transfer the tiny phase-2 archive; extract it into a fresh directory. On LeoMax:

```powershell
# Set these to the actual existing files; do not guess result directories.
.\initialize.ps1 -Phase1Result 'C:\Users\22805\Acceptance\tr443-phase1-result-f496bf77\result.json' -Seed 'C:\Users\22805\Acceptance\tr443-phase1-43acf16a\seed\metadata.sqlite'
```

The script refuses another host, Docker endpoint overrides, remote contexts,
missing/failed phase-1 evidence, wrong image/source labels and changed inputs.
It prints the private volume name; preserve that name for subsequent services.
It neither exports the volume nor prints generated secrets. A preparation
failure removes only that newly owned volume. Device permission denials must be
reported; do not change context, elevate, use WSL or another API to evade them.
PowerShell execution itself has not been verified on this Mac.

## Market data gate

The transmitted phase-1 seed contains product metadata, not market data. No
current phase-2 payload includes market data, credentials, or production Job
exports. There is no qualified market snapshot on LeoMax yet. Stop before
replay rather than fetching production data or silently inventing a binding.

The existing real verifier (`tests.benchmarks.verify_native_celery_job`) uses
`native_t_tl_job.source_binding` and the source-owned LocalCNFutures adapter.
The frozen requirement is T.CFE and TL.CFE
`primary_causal_back_adjusted`, 1-minute LAST external, interval-end available
at close, with OHLCV and an explicit UTC range. It binds the installed Local
Bundle content fingerprint and physical contract member to a unique isolated
installation/node identity. Continuous signals must route to actual listed
CFFEX T/TL contracts; a continuous series alone is not executable input.

Before authorizing any market transfer, obtain a reviewed **non-production**
snapshot with its lawful origin, permitted transfer/use, actual byte size,
per-file relative path and SHA-256, UTC coverage and row counts, Bundle/member
identity, adjustment semantics, roll map, physical contract minute data and
required daily settlement/term-structure data. Derived artifact paths may be
outside the source root; resolve them through the source's artifact storage
configuration. Do not copy a whole data directory, latest fee tables or private
SQLite DB. Source defaults/current fees must not replace required historical
facts. Build/check the frozen source binding using the admitted runtime, then
compare exact source refs and content fingerprints for both modes. An asserted
manifest is provenance supplied for review, not independent proof of permission
or coverage. Synthetic data can test transport/contracts but cannot qualify as
real T/TL or original historical Job equivalence.

## Service and resource gate

Reuse the execution image. Admit official RabbitMQ/CouchDB/Keycloak images by
actual digest, Linux amd64 architecture, size and version compatibility before
starting; no image candidate has been pulled or qualified for phase 2 here.
Charge their compressed/unpacked layers, retained phase-1 image, build residue,
archive/extraction, private state and prospective market data against the same
4 GiB *additional* disk budget. Retain 256 MiB free reserve. If the measured
remaining budget cannot fit the minimal fixture, stop with measured sizes; do
not prune preexisting images or silently increase the cap.

| Container | Memory = memory+swap limit | CPU ceiling |
| --- | --- | --- |
| Controller and single prefork worker | 2048 MiB | 2 |
| Separate Data I/O producer | 1024 MiB | 2 |
| RabbitMQ | 512 MiB | 1 |
| CouchDB | 1024 MiB | 1 |
| Keycloak, disposable H2 | 1200 MiB | 2 |

Total is 5808 MiB. Remove the preparation container before service startup.
Use separate Linux volumes for CouchDB state and shared Unix socket/cache.
All application containers use UID 1000, no Docker socket/capabilities or
privileged cgroup writes. A broker container with `--network=none` can own the
fixture-only network namespace; other fixture services join that container
namespace. Do not create/alter host/VPN/firewall/production networking or expose
ports. RabbitMQ is unauthenticated only within an isolated loopback fixture if
using its default guest identity; never publish its port. Keycloak listens on
18099, CouchDB on 5984. Read the fresh fixture secret files privately to supply
service inputs; do not dump inspect environments or credential-bearing URLs.

Require service health plus actual realm import and resource/owner-lookup client
permissions before a worker. On any failed health/import/identity check, stop;
do not substitute a production issuer or reuse browser/CLI credentials. The
fresh fixture's Keycloak import has only local schema tests, not a live import
receipt yet.

After qualified market input and services: small-window replay first, then
fresh 2 GiB controller cgroups for incremental and precomputed full windows,
using the existing verifier's compare receipt. Check cgroup OOM/swap/peak,
completed bars/orders, exact source refs and routed contracts, fills/equity
hashes, and CouchDB attachment readback SHA-256. Full diagnostics require at
least 1151700 bars and 148278 orders in the existing reference window. Reject
missing/partial results, source drift, attachment/hash mismatch, OOM, swap,
exceeded disk budget, incomplete physical routing or mode disagreement; do not
raise budgets or label the output historical trade-by-trade equivalence.

Cleanup only named fixture containers/volumes after retaining compact receipts;
private secrets remain local and are removed with the disposable fixture.
