# LeoMax execution-only: next minimum integration plan

2026-12-03, #443. **Plan only: no enrollment, deployment, network or grant change.**
Contracts: [ADR188](../adr/188-execution-nodes-and-portable-data-requirements.md),
[execution-node deployment](../../deploy/docker/execution-node/README.md),
[actual isolated pass](../audits/443-leomax-full-chain-pass-2026-12-03.json).

## Stage closed; scope kept separate

Actual fresh synthetic non-Bar factor Job passed all eight stages: real Keycloak
identity, authenticated RabbitMQ, private CouchDB, normal Manager admission and
source offers, published backend/Job list, normal Run submission, AMQP/Rust and
central publication, independent authenticated central read. The last step ran
after the worker stopped, local retained outputs were moved away and CouchDB
restarted. Both selected attachment hashes matched. Controller/worker/reader
PIDs1/32/77 differ; five finite outputs. No OOM/swap/orders/production enrollment;
owned containers removed. Raw receipt hash is
`d432d8a9554728d965bc27686c58e059397052efc37c27519f7375dfcaf60ae0`.

This closes the **isolated synthetic managed calculation/publication/readback**
blocker. It does not close #443 as a whole, register LeoMax, certify real T/TL
orders/trading rules, prove a remote node lease/RPC, test human login/revocation
or PostgreSQL, or exercise the later registered `source_task` daily mandate.
No failed original receipt was overwritten or retroactively marked passed.

The executed source is sealed base `5fb6b09022ae` plus the three exact overlays
in manifest `05799b741c9a36c813880d38f7e9c6b1a14992af6f7cd126fd1866069fb79796`,
not the entire current #443 HEAD. Native hash and immutable runtime image ID
are in the audit. The UI/source-task additions were not inside that sealed
source tree. Keep that distinction in any release decision.

## 1. Freeze the owning authority and proposed descriptor

Choose explicitly the existing organization Manager that will own LeoMax. Do not
infer it from a logged-in desktop, public bootstrap or matching app version.
Record Manager ID, issuer, audience, trusted CA, protocol/capability versions,
unique stable node ID, deployment ref, Linux storage-domain ID, exact queue and
service-port routing property. LeoMax hosts **worker/Data I/O and optionally
market API only**. It must not start another Manager, Keycloak, CouchDB,
PostgreSQL, RabbitMQ or the old Manager/WireGuard images as permanent services.

Use `deploy/docker/execution-node` and the existing `node_cli`/RemoteJobRepository
protocol. The authority retains Jobs/authorization and central publication;
remote node RPC/hashed bounded transfer replaces shared Manager SQLite. The
isolated pass colocated its control plane for testing, so this distinct remote
protocol still requires its own small acceptance. Do not advertise a colocated
service-worker capability as a registered remote node.

## 2. Bind existing local data without bulk migration

Keep `D:\Documents\GTHT-Data` unchanged. Bind the approved existing source subtree
read-only to `/data` and place only node-private descriptor, small source-owned
installation metadata/metadata seed and cache in separate owned Linux state.
Do not copy/rearrange/upload all prices or treat the directory's old name as a
migration requirement. Keep Windows data and Linux cache/kernel domains distinct;
do not claim shared physical pages across the Windows/WSL boundary.

Use source-owned typed bundles and **authority/node/installation/owner/member**
identity. Freeze bundle version, metadata fingerprint, adapter ID, column/Bar and
clock semantics, real coverage and observed source revision. Multiple bundles,
same product on multiple nodes and derived continuous variants remain separate
offers; no first-name/path/first-result fallback. The LeoMax legacy physical
Parquet compatibility adapter already passed a small real factor probe, but
that is not a complete trading metadata contract.

The existing public metadata DB lacks lifecycle and historical field tables.
Do not fabricate those rows. Initially advertise only proven research coverage;
before a T/TL trading replay, obtain source-owned contract lifecycle, historical
fees/margins/settlement and causal roll inputs with actual effective/available
clocks. The real non-trading probe remains valid separately. Empty/unknown offers
must not become a schedulable promise or be replaced by another machine's path.
Non-Bar research and registered source-task RPC support must be checked against
the actual remote protocol; the current source-task implementation supports
first-party same-Manager service workers only. Do not silently route it to LeoMax.

## 3. Normal scoped service identity and reversible registration

The authorized administrator provisions a distinct normal Keycloak node service
client bound to the selected node/Manager/audience and `tr:execution:node` scope;
only explicitly permitted delegated principals may submit. Use a separate
least-privilege market identity if market serving is required. Store secrets in
owned secret files, never transfer browser/CLI user tokens or reuse synthetic
fixture identities/secrets. Existing UMA resource-scoped `use` authorization for
the user, node and selected source installation is required in addition to node
registration. Do not create broad realm-admin roles.

The register endpoint validates exact node/Manager/installation identity and
publishes a60s heartbeat lease. Permission checks remain on control RPC; a lease
alone grants no access. After explicit approval, register only the reviewed
bounded descriptor. Verify its exact refs in the authorized directory and a
small normal preview; do not edit production DB rows or publish empty offers.

Rollback/revocation plan: stop new scheduling, drain/cancel owned active Jobs via
the normal authorized API, stop worker/market/Data I/O, revoke the node/market
service client credentials and relevant normal `use` grants/queue credentials,
and allow the directory lease to expire. Confirm no new target admission after
expiry. Existing in-flight computation is not guaranteed to stop instantaneously
by token revocation; explicitly cancel/stop it. Retain central immutable results,
receipts and original market data. Remove no shared databases or old archives.

## 4. NAT, reachability and trust boundaries

Node initiates HTTPS control/registration/lease/result traffic to its owning
Manager, Keycloak authentication as configured, and AMQP/TLS to the designated
broker. Constrain RabbitMQ identity/vhost/queue ACL to actual required target
operations. No Manager DB or CouchDB admin credentials go to the node.

If Manager must query LeoMax market data, it also needs an approved reachable
market endpoint with normal `tr:market:read` authorization. Default loopback is
not reachable through NAT. Outbound control/broker connectivity does not prove
reverse market reachability. Choose the site's approved private route, e.g.
existing WireGuard, and validate TLS/DNS/CA and necessary directions. Do not
open public LeoMax ports, create NAT forwarding, deploy VPN or alter firewall
rules implicitly. Compose service DNS is internal; prefer it over fixed container
IPs. PostgreSQL's existing tunnel is not a generic node/broker network grant.

No port scans or new connectivity probes are part of this plan. Exact endpoint
checks become authorized operations only after targets/routes are reviewed.

## 5. Version/resource admission and first remote acceptance

Reuse the tested Linux amd64 native runtime only after checking effective source,
protocol and dependency compatibility with the selected Manager. The immutable
image's built-in source does not include all #443 overlays; declare them or
produce a separately approved, reproducible release artifact. Do not pull a tag
and assume ABI or source parity. GPU/CUDA is not needed. Client versions may
differ without changing authority or node topology.

Start with one worker/concurrency1/prefetch1. Candidate ceilings from the existing
Compose are worker2GiB, Data I/O1GiB and optional market512MiB (~3.5GiB total),
2CPU aggregate initially; explicitly configure per-container CPU budgets because
the template's defaults do not guarantee an aggregate2CPU bound. Verify actual
limits/no-swap, bounded input chunks, cache size, resource recycling and data I/O
permissions before a Job. Never give it all24 logical CPUs merely because they
exist. The actual isolated runtime peak was892,252,160B/~851MiB under2GiB;
this is not a measured complete remote node memory total or full T/TL budget.

Original acceptance accounting is still cumulative: peak3,900,725,989B of4GiB,
256MiB reserve, leaving125,805,851B (~120MiB) after reserve and58,696,987B after
the existing64MiB guard. Do not reset that baseline, delete evidence to fit, or
reuse the template's512MiB disk cache under this remaining allowance. A small
remote smoke can propose <=16MiB cache/<=32MiB new total owned state, contingent
on actual live accounting and no image/source copy. A persistent production node
needs a separately explicit writable-state/cache/artifact/log allowance; no
budget increase is authorized by this document. Original data is mounted, not
charged as a new copy. Estimate downloads from actual immutable image admission;
if missing or incompatible, report exact size before any new acquisition.

After the reviewed authority/network/credentials/descriptor and budget operations
are explicitly approved, run one tiny synthetic remote Job through the real
registration/lease, normal user preview/submit, target queue, node RPC and central
readback. Then check controlled cancellation/restart and revocation/lease expiry
under that approved test scope; do not make it a perpetual test gate. Only then
bind one read-only existing local source and run a minimal covered factor window.
A real T/TL trading run waits for its actual metadata inputs, not a fabricated
placeholder. Neither stage permits real broker orders.

## Explicit approvals still required before external action

- Selected Manager/Keycloak administrator's service-client provisioning, resource
  `use` grants and reversible node enrollment.
- Any broker listener/ACL change, private route/VPN/firewall/NAT or market-endpoint
  exposure, with exact targets, least privilege and rollback reviewed.
- Persistent execution deployment/version publication and any extra disk/image
  allocation beyond the remaining original allowance.
- The first real cross-machine Job and its named data/outputs/resource scope.

No external action above was performed. This #443 phase ends with preserved
actual isolated proof and this bounded plan; it does not declare production ready.

## Public authority selected; concrete preparation

Max confirmed LeoMax belongs to the existing public TradeResearch Manager.
The [public-node preparation](leomax-public-node-preparation.md) records its
available `remote-main`/version evidence, cross-version differences, unproven
broker/private-route prerequisites and non-activating local drafts. No new
Manager is proposed. Normal enrollment/deployment still remains unperformed.
