# Implemented execution-only release and next operator actions

Implementation: `0ef2372b8`, `db6be80fa`, `d7f2ad015`; extra compatibility tests
`3d0bc694b`. [Machine-readable evidence](../audits/443-leomax-execution-implementation-2026-12-03.json).
These changes are working code/configuration, not an enrollment or image build.

## Delivered

- `deploy/docker/execution-node/compose.yaml` now contains **worker + Data I/O
  only**, no published ports or market credential interpolation. Both use readonly
  roots, bounded /tmp and no extra swap; aggregate default CPU1.5+0.5=2.
  Optional market access is explicitly in `compose.market.yaml`, with only its
  own credential mount. Optional `compose.source.yaml` reuses an explicit
  readonly source view without covering the image's native/vendor dependencies.
- `runtime.settings.example.json` fixes the existing nested layout using
  `source_data_dirs.LocalCNFutures=/data/LocalCNFutures`; the actual physical
  inventory root is `/data/LocalCNFutures/data_mink_product`. No data is moved.
- `scripts.server.prepare_execution_node` is an actual offline command. It
  validates target/installation authority and node, delegates source-owned
  bounded inventory, writes per-object inventory/repair reasons, and creates
  a runtime descriptor only for a fully candidate selection. It neither logs
  in nor registers; partial objects are not silently dropped or tombstoned.
- Source inventory now shares the legacy/canonical identity schema resolver with
  its actual reader. A price-only schema is not advertised as a usable identity.
  The footer-only metadata explicitly requires row identity validation at read;
  no canonical reader/owner check was weakened and no price rows were copied.

## Actual local validation

The Docker Compose5.5.1 CLI **really rendered** base, optional market and explicit
source-view configurations with a deliberately nonexistent daemon socket.
No Docker service/image operation occurred. Base requires no market variables.
Read-only D-source binds, exact worker command, two-CPU total, CA projection and
no-swap limits were checked in the rendered JSON.

Current node JSON RPC was exercised against **the actual recorded public
Manager service code** from `a69d6b...` and current code, using local owned Job
repositories and a deterministic in-process JSON client. The real assignment,
attempt, owner and hash guards run. Positive register/plan/claim/heartbeat/
progress/cancel-query/two-block upload/verified publication handoff/terminal all
pass. The Couch publication adapter is a fixture; no live OIDC, AMQP or CouchDB
proof is claimed by these tests.

A serialized Alpha rolling2 plan passes unchanged through both Manager variants
and executes in the actual installed Rust `FactorPlanState`. Actual Rust batch
computation gives the same values `[NaN,3,6]`; no Python factor fallback or native
rebuild. This proves that narrow native-plan path, not every expression/import
or full trading RunSpec on the recorded public version.

The advanced capability difference is explicit: the public snapshot lacks the
`adjustment_inputs` extension and requires a common adapter. Current code has
positive frozen adjustment-input RPC and multi-member source binding tests.
These require the corresponding Manager capability update before those uses;
no downcast, data substitution, future-data fill or relaxed guard was added.

Synthetic legacy Parquet preparation preserves source bytes, uses only selected
footers and emits the correct profile/descriptor with an empty market endpoint.
No actual LeoMax D-drive inventory was run from this Mac. Normal hooks passed
155,126,127 tests in the corresponding implementation commits; the additional
advanced contract commit passed7. No completed isolated Job was rerun.

## Small fixed artifact

`.artifacts/releases/443-leomax-execution-only-d7f2ad015.tar.gz`

- 11,068B archive /30,348B expanded.
- Archive SHA256 `faa697574702420bc1a299847177df2c954d6e379c83cba1222fcc4f06ffc575`.
- Manifest SHA256 `67c5109780988c3ce5e0e9ecc6f165d921dda30872078c233fee8f6652d70021`.

It contains the actual compositions/settings/README and two pinned patches:
`node-source.patch` applies only the new metadata preparation/identity helpers
above to existing source base `5fb6b09022ae72a881cf675488e070c8ac8266dc`;
`public-manager-report-read.patch` is the previously reviewed local report-Bearer
correction prepared specifically against public source `a69d6b...`. The latter
is an **independently approved production change**, not automatically applied by
any node command. It does not change UMA or forward a local token remotely.
Its source was syntax-checked; normal positive report-transport tests remain the
separate94bd40c12 evidence. Never apply it to an unverified live tree.

The packet has no prices, credentials, wheel, image or complete new application.
Reuse the qualified immutable native image
`sha256:310e1081311478563faf80ee7ff5e2bc2f53c3d40bc057f3b786dc26fe65b757`
and the already present sealed source snapshot, with truthful effective-source
receipt. The packet's composite deployment ref is
`source-4aa309e356dcde771bdbf9839cac2890824908fce1549b36b1323f78eeb77d01`.
It binds the exact source base, patch and native image. It is not an invented
Git commit or a rewritten image-owned receipt, and does not grant access.

Patch application was actually checked in a disposable local source view,
including the sealed marker file. If creating a new approved view on LeoMax,
keep the original v2 tree unchanged. From its **neutral parent directory**:

```sh
git apply --check --directory=source-view /path/to/node-source.patch
git apply --directory=source-view /path/to/node-source.patch
```

Run outside `source-view`: its source marker is not a valid Git checkout. All
changed output bytes were compared with committed implementation. This command
was run only against a tiny local disposable fixture, not on LeoMax.

The optional source composition expects the verified source-view root and mounts
it readonly at `/data-io/source`, with node runtime settings at `/data-io/.settings`.
Preserve its `.git` source marker for the existing settings lookup. The source
view's actual base+patch identity is installer-owned; the qualified image's own
revision/ABI stays separate. Do not alter an installed image receipt to pass a
version check. A copied source view is12,626,702B before the tiny patch; this is
application code, **not a copy of D-drive data**.

## Exact offline preparation after operator-supplied metadata

Use the reviewed source view and its installed Bundle manifest, not a fabricated
bundle fingerprint. Fill small target/installation/bindings JSON from actual
approved identities and explicit physical products. Execute this normal command:

```sh
python -m scripts.server.prepare_execution_node \
  --target /config/target.json --bundle sources/Local/bundle.json \
  --installation /config/installation.json --bindings /config/tl-t-bindings.json \
  --member LocalCNFuturesContractMIN1 \
  --data-root /data/LocalCNFutures/data_mink_product \
  --output /node-state/prepared-new
```

A returned descriptor is only metadata preparation. It still needs the normal
service identity, existing user `use` grants, deployment-version and source
admission before actual registration. No new scheduler, Broker or Manager exists
on the node. No part of preparation generates credentials or opens a listener.

With the completed normal node environment, real config rendering is:

```sh
docker compose --env-file /path/to/node.env -f compose.yaml config --format json
# Explicit reviewed source view, when used:
docker compose --env-file /path/to/node.env -f compose.yaml -f compose.source.yaml config --format json
```

These commands do not need a daemon and do not start the worker. The existing
production startup/registration command remains withheld until its precise
external operations below are authorized.

## Remaining external operations, not more planning work

1. Confirm the *current* public `remote-main` build and execution verifier
   configuration/CA from its authorized operational records. The recorded
   `a69d6b...` contract is historical. Approve only needed compatibility patches;
   the basic RPC/JSON/Rust path has offline evidence, advanced capabilities need
   the matching Manager implementation. Do not roll the entire#443 tree forward
   merely to equalize SHAs.
2. Reuse a normally provisioned Manager verifier/node client if its protected
   deployment receipt matches this node and authority. Otherwise the authorized
   administrator uses the existing execution-client provisioner and queue ACL
   process. Client-secret issuance, source/node `use` grants and any necessary
   Manager env/reload are distinct explicit admin/deployment actions. No user or
   synthetic fixture token can stand in for this identity.
3. Supply the actual existing broker TLS/vhost/target-queue route. With an already
   reachable broker and those grants, compute-only enrollment needs no new NAT
   or LeoMax inbound port. If the route/listener/ACL does not exist, approve that
   specific private change first. No public AMQP port or WireGuard peer is opened
   by this release.
4. Authorize persistent **worker/Data I/O-only** start, reversible registration
   and the named first small remote Job. The eight-stage colocated synthetic
   acceptance stays complete; do not repeat it as an enrollment substitute.
   Check exact refs, lease/expiry, remote source loading and central readback.
   Real T/TL trading still needs genuine lifecycle/history/settlement/fee/roll
   metadata. No real trading or migration of prices is included.

Original4GiB cumulative cap,256MiB reserve and64MiB prospective guard stay intact.
Latest actual peak3,900,725,989B; after the41,416B packet charge and original guard,
58,655,571B remain before any new state. A12.6MB source view+16MiB cache can fit
within the proposed32MiB smoke-state ceiling only with bounded small logs/results;
actual host/Docker sampling remains decisive. Do not reset the baseline or prune
evidence. Persistent larger cache/log/artifact allowance requires explicit size
approval. No native/compiler cache or new image download was added here.

Rollback is still normal drain/cancel, stop only node services, revoke normal
node/queue access and expire its60s lease; retain source data and central evidence.
This release neither registers the node nor changes a production database.
