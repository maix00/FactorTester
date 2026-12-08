# Execution-only node

The base Linux Compose starts one Celery worker and one host-local data-I/O/cache
service, **no Manager, SQLite replica, CouchDB
credentials or second broker**. Use a tested versioned
execution image; configure the owner-only node descriptor and scoped Keycloak
clients before `docker compose --env-file <node.env> config` / `up -d`.
No market client, market secret or host port is required by this base file.
The optional market service now requires an explicit second file:
`docker compose --env-file <node.env> -f compose.yaml -f compose.market.yaml config`.
Only enable it after its identity and private reverse route are authorized.
The worker's database is private metadata, not an alternate Job authority.
Set `TR_NODE_RUNTIME_SETTINGS` to a node-owned JSON settings file containing
the values from `runtime.settings.example.json`. In particular, the existing
D-drive layout needs `source_data_dirs.LocalCNFutures=/data/LocalCNFutures`;
`data_dir=/data` alone would point the legacy provider one directory too high.
Worker (and optional market) mount it read-only at the runtime's existing settings path;
do not mount the Manager's database or settings into an execution-only node.

LocalCNFutures also needs its source-owned product metadata. An empty node-private
`metadata.sqlite` does not provide that catalog. When the existing source SQLite
database also contains accounts or Jobs, never copy or mount the whole database.
The explicit operator command below exports only the product catalog, lifecycle
and historical-field tables into a new bounded (16 MiB maximum) read view:

```sh
python sources/LocalCNFutures/metadata_snapshot.py \
  --source /operator-owned/mixed.sqlite \
  --output /node-owned/source-metadata/local-snapshot.sqlite
```

Run from the qualified source checkout on the source owner, not during discovery,
heartbeat or worker startup. Preserve the receipt and snapshot hash; grant the
existing runtime UID read access only to this new derivative file and mount the
source-metadata directory read-only. Set the runtime settings `sqlite_db_path` to
its container path. The worker bootstrap still uses its separate private metadata
cache for execution bookkeeping; Jobs remain on Manager. No original source file
or clock is changed. Null availability stays null, and zero lifecycle rows stay
zero: this export alone does not establish historical trading readiness. Re-export
only by an explicit source update, using a new filename and freezing that version.

Manager owns its Job repository, dispatcher and RabbitMQ. The node connects to
that broker with ACLs restricted to its target queue. Distinct Managers use
independent registrations/worker instances; connect independent brokers through
RabbitMQ Federation/Shovel only where routing requires it. HTTP discovery and
market reads do not go through RabbitMQ. No custom message forwarder is added.

`data-io` is the only cache producer for the Nautilus replay path in this
execution-node Compose. It reads source/catalog files in bounded Arrow batches and publishes immutable
IPC files under the existing shared-cache budget. Workers receive file
descriptors over the private Unix socket and memory-map the same host files;
Arrow bytes do not travel through HTTP or Python. This fast path requires Unix
file-descriptor passing. Nautilus itself supports Windows Server 2022 x86_64,
but this Compose and its FactorTester worker/data-I/O transport are Linux-only;
a Windows node must not advertise execution capability until its worker package,
authentication, source adapters, and data transport are implemented and tested.
The planned Windows/cross-host transport is bounded Arrow Flight; it is not
implemented yet. The chart API still has its chart-specific cache reader. Keep
`TR_DATA_IO_SOCKET_ROOT` on the same host and grant access only to the Manager
and workers allowed to read these installed sources. The bounded chart API
still uses its existing chart-specific adapter and is not yet routed through
this replay data-I/O path.

Set `TR_MANAGER_ID` to the owning Manager's stable identity, and set a distinct
`TR_EXECUTION_NODE_ID` for each installed node. The Compose project maps
`TR_MANAGER_ID` to the legacy cache-scope variable `FACTORTESTER_SERVER_ID` so
the Manager and colocated worker use the same shared-cache authority; it must
never be inferred from the worker container hostname. A Manager and node may share
`TR_SHARED_CACHE_ROOT` **only when their complete resource policy is identical**:
`TR_SHARED_DATA_CACHE_BYTES`, `TR_SHARED_DATA_ENTRY_BYTES`, the cache entry limit,
and `TR_DATA_QUERY_CONCURRENCY`. The policy is stored once at the host cache root,
not once per authority/owner subdirectory. Inspect the existing `policy.json`
before mounting an established root; changing a scope or hostname cannot make
incompatible budgets share that root.

If the node has a smaller budget than the Manager, assign it a dedicated
owner-controlled cache directory. Its worker, catalog subprocesses and Data I/O
producer must all use that same directory and policy. Preserve the smaller
budget; do not raise it to match the Manager, replace a live policy, or delete
in-use cache files. A different cache pool changes buffer reuse only, not source
identity, authorization or the declared physical storage domain. Verify actual
multi-process staging and shared-input replay with the same image before a
normal Job; a healthy Data I/O ping alone does not exercise its lazy cache
factory. Keep the old mount available for rollback until acceptance succeeds.
Also configure the deployment descriptor,
Keycloak issuer/client/secret and explicit audience. Manager needs execution
introspection credentials plus scoped federation and market clients. Tokens
carry `tr_node_id` or `tr_manager_id`; delegated Manager clients must have an
explicit `tr_principals` array and separate `tr:federation:submit` permission.
Never grant node tokens federation submission permissions. TLS/private CA is
required outside loopback; mount the CA with a site-specific override when used.
Do not place credentials in the descriptor, source tree or browser payloads.

Same-kernel containers can mount the same source files/cache directory and use
the same `TR_SHARED_STORAGE_ID`. Their installation/source identities remain
different. Separate machines and Docker Desktop/native macOS cannot share
physical pages. The worker uses one prefork child so Celery can recycle its
process after a task; its default 1 GiB RSS threshold is not a hard limit. The
container limit remains 2 GiB by default with swap disabled (plus 512 MiB for
the market service),
and earlier builds reached about 3.84 GB RSS on the full T/TL replay. The
current macOS full-window replay used about 1.86 GiB RSS with a separate Data I/O
process. The Linux 2 GiB cgroup acceptance still requires a full Job and its
cgroup peak and OOM counters. Recycling controls memory retained between tasks.

The worker also enforces `TR_MAX_INPUT_BARS`, which defaults to 1,000,000 input
Bars across the staged signal and physical catalogs. Set a higher value for
the isolated full-window acceptance if its source receipts exceed that count.
This changes the input count limit. The worker and Data I/O service continue
to enforce their separate memory limits.

The desktop user's local runtime is a different, private execution option. It
is started by the signed-in desktop user on that user's computer; it does not
register through this Compose, appear in Manager node discovery, or accept jobs
from this or another Manager. The Manager may authorize and serve its signed
download package, but it does not invoke the user's local runtime. This
operator Compose is only for Manager-managed execution nodes and does not
auto-download or enable the desktop runtime. No local-runtime package is
published until a signed catalog entry and matching artifact are installed.

## Windows host admission

A Windows computer can host this Linux execution node through WSL2 and a
compatible Linux container engine. The worker, Data I/O socket and shared
cache must live in the same Linux environment. Give that environment a unique
storage-domain ID, separate from the Windows host and every other machine.
Keep active Parquet, cache and node-state files in its Linux filesystem.
Check source adapters against the mounted paths before advertising offers.
ChatGPT device access and a signed-in desktop application do not enroll a
Manager-managed node.

For LeoMax, the reported 32 GB RAM and x86_64 CPU are sufficient to attempt
one bounded worker. These hardware details have not been independently
verified on that machine. WSL2 access, a running container engine, a compatible
tested image and the following network/identity configuration remain prerequisites.
The installed Python 3.13, Git and Node do not supply this runtime. Reuse a
tested Linux amd64 image with its matching Alpha/Nautilus wheels. CUDA and the
reported RTX 5060 are not prerequisites for the current CPU factor/replay path.

| Connection | Direction and authority |
| --- | --- |
| Node registration, leases, Job RPC and result upload | Node to its owning Manager over authenticated HTTPS. Node tokens bind issuer, audience, node and Manager, with `tr:execution:node`. |
| Work delivery | Node to the owning Manager's RabbitMQ, with ACLs limited to the exact target queue. The Compose bundle supplies no broker listener or external firewall rule. |
| Market API | Authorized Manager to the node's advertised market endpoint with `tr:market:read`. The default host binding is loopback, so it does not provide remote reachability. |
| Local data batches | Worker to Data I/O over a private Linux Unix socket and shared immutable cache files. |
| Persisted authority | Manager retains Jobs and publishes verified reports. Node SQLite is private metadata. Node report/input transfers use bounded, hashed HTTP blocks, without direct access to Manager SQLite, PostgreSQL or CouchDB. |

Use an existing approved private route, such as the site's WireGuard network,
for broker and market reachability. A node behind NAT can initiate control and
broker connections, but its market endpoint also needs a Manager-reachable
route. Site-specific listener, TLS and routing configuration must be reviewed
before activation. PostgreSQL's independent tunnel does not authorize general
node or broker access. Never reuse a desktop user's browser session as the
node service identity.

Node registration has a 60-second directory TTL and requires continuing
heartbeats. Registration alone grants no user access. The user needs the
existing resource-scoped `use` authorization for the selected node and source
installation. The descriptor must identify the actual tested service deployment,
Bundle version/fingerprint, offers and adapters; empty offers cannot satisfy
data requirements.

Before enabling a persistent node, validate Compose without starting services,
verify CA/issuer/audience and the exact queue ACL, and review the proposed
descriptor and resource grants. Then run an isolated one-worker acceptance
against a non-production Manager/broker namespace: register, check permissions
and expiry, preview/submit a small frozen T/TL Job, download and hash-check all
selected outputs, exercise cancellation and worker restart, and compare both
factor modes on identical source inputs. Retain cgroup peak, swap/OOM counters,
elapsed time and disk peak. Start with 2 CPUs, one prefork child and prefetch one;
budget worker, Data I/O, market service and OS headroom separately. The existing
2 GiB worker and 1 GiB Data I/O defaults require workload-specific verification.
This procedure does not authorize production registration, new grants or trades.


## Local source preparation (no registration or price copy)

Use the actual reviewed source package/runtime and its source-owned Bundle
manifest. Supply small target/installation/explicit-bindings JSON files; source
owner, node and Manager must match. Run in the Linux node's current source tree:

```sh
python -m scripts.server.prepare_execution_node \
  --target /config/target.json --bundle sources/Local/bundle.json \
  --installation /config/installation.json --bindings /config/tl-t-bindings.json \
  --member LocalCNFuturesContractMIN1 --data-root /data/LocalCNFutures/data_mink_product \
  --output /node-state/prepared-new
```

The command reads at most64 explicit source bindings and the existing bounded
footer budget, never walks/copies price data, logs in or registers. It reuses
`execution_node_inventory` and the source's canonical/legacy identity schema
resolver; row identity is still checked at actual read. It writes inventory and
per-object repair reasons into a new owned directory; a ready `node.json` is
written only when every selected binding has a candidate. Preparation creates
no permissions. Partial/missing inputs remain visible rather than silently
being dropped or interpreted as deletion. Paths are node-local; do not use the
Manager's settings or SQLite. No lifecycle/fee/margin/settlement rules are invented.

Both base services have readonly roots, bounded /tmp, no extra swap, and a
2CPU aggregate default (worker1.5 + Data I/O0.5). Point `TR_NODE_CA_ROOT` at an
existing reviewed directory mounted readonly as `/run/trust`; if custom trust
is needed, set `TR_CA_FILE_IN_CONTAINER=/run/trust/<approved-public-CA.pem>`.
Only public CA material belongs there; no verifier/administrator keys.
Normal node client secret remains a separate readonly file. No TLS bypass.

Real `docker compose ... config --format json` is exercised with a deliberately
nonexistent daemon socket; base rendering requires no optional market variables.
The recorded-public compatibility fixture runs actual old Manager service code
against current node JSON RPC and Rust plan execution, not a live enrollment or
permission grant. Advanced mixed-adapter/adjustment RPC still needs the matching
server capability; do not silently route a Job to another data source.


## Existing qualified image with an explicit source view

To reuse qualified native binaries without rebuilding, the optional
`-f compose.source.yaml` mounts a separately reviewed source view at
`/data-io/source` and its node settings at `/data-io/.settings`. It preserves the
image's application/vendor files and revision receipt. Do not mount over
`/opt/factortester/app` and hide installed dependencies. A source view created
from the existing sealed5fb6 snapshot must keep its source marker and exact
base+patch manifest; never modify the original packet. Its truthful composite
source deployment identity belongs in the descriptor. The image and native ABI
remain separately pinned. No receipt is overwritten to claim an unrelated SHA.
This optional mode must be reviewed together with normal source/adapter version
admission, and does not register a node or provide credentials.
