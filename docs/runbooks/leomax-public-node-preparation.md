# LeoMax -> existing public TradeResearch Manager: preparation review

2026-12-03, #443. No network requests/probes, credential access/provisioning,
production edits, registration, container start or Job rerun in this review.
Draft: [plan.json](../deployment-drafts/leomax-public/plan.json) and
[runtime env template](../deployment-drafts/leomax-public/runtime.env.example).
This refines the [execution-only plan](leomax-execution-only-next.md).

## Authority is now selected

LeoMax is a pluggable execution node of the **existing public** service at
`https://101.133.144.27:7998`, not another Manager or database. Formal historical
Job/storage receipts identify the server as `remote-main`. The recorded issuer
is `https://101.133.144.27:7998/identity/realms/traderesearch`. The most recent
available authorized deployment/control receipts, dated2026-12-02, show Manager
`a69d6bbaa7bfc4893da8199578ce0772b06da23d`, worker/Data I/O
`823a4a67c3e417ecaf4b6f3574d2035ea68880d7`. No live version or current trust
fingerprint was queried tonight; identity/version must be reconfirmed from the
normal current deployment record before enrollment.

Evidence: [release preflight](../audits/443-public-release-preflight-2026-12-02.md),
[control follow-up](../audits/443-public-control-readonly-2026-12-02.json),
[historical Job readback](../audits/443-public-historical-readback-2026-12-02.json).
The isolated eight-stage success remains valid in its distinct private fixture.

## Static version/protocol result

Compared the recorded public Manager source with isolated source base
`5fb6b09022ae72a881cf675488e070c8ac8266dc`, using already present Git objects:

| Boundary | Result | Consequence |
| --- | --- | --- |
| execution API route table | identical | register/Job/result-file/report entrypoints exist in both |
| service token verifier contract | identical | issuer/audience/node scope unchanged; no new identity mechanism |
| neutral deployment/install/Bar types | identical | stable source/node identity representation reusable |
| DispatchMessage JSON | schema2 and fields identical | offline serializer/parse contract passes |
| node service/RPC | different | newer source has adjustment-input RPC and stricter verified result publication; public version restricts mixed adapters |
| remote repository | different | do not infer full request/response or source/factor-plan compatibility |
| Local bundle declaration | different | exact member/fingerprint/adapter offers need source-owned review |
| Alpha/Nautilus | public78008d8/fd9b4e1 vs admitted runtime1e88eda/8506757 | per-process ABI must match; cross-version factor plan still unverified |

No whole-network version equality is required. Equally, equal envelope schema is
not complete compatibility. Freeze the chosen Manager build, effective node
source/overlay receipt, native pins and actual supported capabilities. The
admitted immutable Linux image `sha256:310e1081...` contains revision `d91314c4...`;
the successful test mounted source5fb6 plus three overlays. It is not a ready
permanent image of current#443. The actual image/source deployment receipt must
agree with final `deployment_ref`; do not overwrite the receipt or invent a SHA.
If the current public code lacks a required capability, prepare a minimal
separately approved compatibility/release change; do not deploy all#443 history
or register first and discover semantic failure through production Jobs.

## Initial role requires no LeoMax inbound port

Only `worker` and `data-io` run. The optional market service and endpoint are
omitted initially. Source metadata offers and local reads serve execution;
selected results return through the existing Manager RPC/publication path.
No Manager/Keycloak/RabbitMQ/CouchDB/PostgreSQL/WireGuard server starts on LeoMax.
The candidate node ID `leomax-exec-01` and installation ID are proposals, not
assigned credentials or existing registrations. Service port8000 is a routing
property in the descriptor, not a requested public host-port mapping.

Celery `create_app()` derives the node target route from its descriptor when
`TR_MANAGER_ENDPOINT` is set. The target queue is
`<existing broker prefix>.<target_route(target)>.8000`, matching the publisher;
it is not the broad shared queue. An offline test of the actual factory and
publisher confirms this without connecting to a broker or acquiring tokens.
Final queue ACL must use the actual descriptor hash/prefix, not a guessed name.

Outbound connections needed: existing Manager HTTPS, its configured Keycloak
HTTPS, and the actual designated AMQP/TLS broker/vhost/queue. The recorded
public Compose exposes Manager/artifact and federation UDP services, not a
reviewed LeoMax broker listener. Existing IPAM recovery retained public
WireGuard rules; its Docker transport network record is only internal container
membership and does not establish a LeoMax peer/route. The separate database
WireGuard tunnel is not general broker permission. No current protected peer
inventory, LeoMax route or externally usable private broker endpoint/ACL is
proven by the transferred material. No VPN secrets were read or new probes made.

**Can this be done without network/firewall/policy change?** Conditionally yes:
if the existing broker is already privately reachable from LeoMax with the
required scoped ACL, HTTPS/CA and normal execution verifier are configured, and
node/source grants already exist. The compute-only role needs no reverse NAT or
inbound port. Those prerequisites are not yet evidenced, so a zero-network-change
activation cannot honestly be promised. If broker routing/listener/ACL is absent,
that is a separate explicit network/administrator operation. Do not publish5672
to the Internet, create port forwarding or borrow another service's tunnel.
Adding a future market endpoint has an additional Manager->node private-route
requirement; it is not necessary for this first compute-only role.

## Normal credentials and grants: precise configuration requirements

First inspect the existing protected **deployment receipt metadata**, not secret
values, for an already provisioned Manager execution verifier and LeoMax node
client. Never use an app/browser/CLI token or isolated fixture identity. On the
Manager, `authenticate_service` uses an existing verifier instance or these
normal settings: `TR_OIDC_ISSUER`, verifier `TR_OIDC_CLIENT_ID`,
`TR_OIDC_CLIENT_SECRET_FILE`, `TR_OIDC_AUDIENCE` (Manager ID), optional backchannel.
These are distinct from human `TR_USER_OIDC_*` settings. The current template
alone does not prove running execution verifier configuration exists.

If absent, the authorized identity administrator uses the existing
`scripts/migrations/keycloak_execution_client.py:provision` workflow: create the
restricted node-bound confidential client with `tr:execution:node`, node claim,
Manager and introspecting-client audiences, no human/admin grants. If a Manager
verifier already exists, explicitly reuse its protected receipt/client ID;
the provisioner refuses overwrite/rebinding and does not copy the verifier
secret into node credentials. No provisioning method was called here.

The node receives only its own normal client secret file; Manager retains its
verifier secret. User `use` permission for the chosen node/source installation
is independently required. Broker credentials/ACL are separate from OIDC.
Missing clients/grants/queue accounts need normal administrator creation, not
an authorization-check change. If Manager lacks the execution verifier env or
secret mount, its config/reload needs explicit production-deployment approval.
No new scopes, broad roles, permission bypass or policy redesign is proposed.

Trusted CA must be the current authenticated deployment's CA. If it is not in
the image trust store, project the public CA read-only and set the existing
`FACTORTESTER_FEDERATION_CA_FILE`; do not disable TLS verification. The current
Compose accepts an in-container CA path but does not itself supply that file.
A reviewed deployment projection/mount is therefore required when using a
custom CA; the placeholder env is intentionally not deployable.

## D-drive source and Linux runtime

Reuse existing `D:\Documents\GTHT-Data\sources\LocalCNFutures` read-only as
`/data/LocalCNFutures` (the parent source mount is `/data`). No full copy,
renaming/rearrangement or upload. Keep Unix socket, cache and private metadata
in the same Linux kernel domain on separate owned Linux state, not D-drive
source sidecars. Docker Desktop Linux/amd64 native execution already passed;
Windows Python/Swift and GPU are not the worker runtime.

Install only explicit source-owned bundle metadata/adapter configuration and a
small reviewed node-local settings file. Use `scripts/server/execution_node_inventory.py`
against the mounted actual data and at most64 explicit bindings: it performs a
bounded source-owned inventory when explicitly invoked, never at listing or
heartbeat. Do not run it on the unavailable D-drive from this Mac. Pin owner,
authority/node/installation/member, version/fingerprint, real coverage and clock
semantics. Missing lifecycle/history/settlement/fees/roll facts remain missing;
source-owned legacy schema compatibility does not fabricate them.

Draft offers remain empty because actual admitted entries are not supplied here;
this is a review placeholder, **not a proposal to enroll an empty useful node**.
No claim is made that arbitrary non-Bar source tasks already use the remote Bar
node protocol. Select only explicitly qualified capabilities, then expand them
through their existing contracts. Reuse the source's schema adapter; do not
weaken canonical identity checks or treat matching product display names as
matching source identity.

## Draft validation and bounded deployment sequence

The JSON wrapper has no top-level `target`, so the existing loader does not
mistake review material for runtime `node.json`. The neutral target parses,
but its unresolved deployment marker intentionally fails the installed-image
revision check. The proposed runtime env contains only nonsecret placeholders.
Three ordinary offline tests pass: actual descriptor/revision guard, recorded
public envelope representation, and factory/publisher queue equality. No live
protocol, grant, reachability or native plan compatibility is asserted by them.

1. Administrator/coordinator supplies nonsecret current deployment metadata:
   Manager ID/build, trusted CA identity, existing verifier/client IDs and
   credential-file **presence**, broker host/port/TLS/vhost/queue prefix/ACL scope,
   and whether a LeoMax private peer/route already exists. No secret values.
2. Resolve code/native-plan compatibility and exact approved effective runtime.
   Complete node-local inventory and deployment descriptor, source owner and
   actual offers. Finalize exact queue and normal identity grants.
3. Render reviewed **worker/Data I/O-only** configuration using existing
   execution-node roles; omit optional market configuration, port publication
   and its required credentials. Current template's optional market fields are
   required interpolation variables even when not launched, so the draft cannot
   simply be passed to `compose up`. Supply custom CA projection if necessary;
   set Data I/O no-swap as well as worker, aggregate CPU/RSS and bounded tmpfs.
   Validate effective configuration offline before any persistent start.
4. Obtain explicit permission for persistent deployment/normal registration and
   named first remote synthetic Job. Register using the existing scoped API;
   require60s renewable lease, exact refs and existing resource `use` grants.
   Stop on source/version/identity mismatch, no alternate-path fallback.
5. After that separate approval, one small remote synthetic Job validates the
   distinct remote RPC/queue/central read path. Do not rerun the completed
   colocated eight-stage experiment. Then a small covered local-source factor
   window; full T/TL trading replay needs its genuine rule inputs.

Proposed ceilings: worker2GiB + Data I/O1GiB,1.5+0.5CPU, concurrency/prefetch1,
no swap, cache16MiB/entry8MiB, new smoke-owned state<=32MiB. No permanent
storage increase is approved. Original cumulative peak3,900,725,989B,4GiB cap,
256MiB reserve and64MiB prospective guard remain; current live free bytes must
be measured before action. A lasting cache/artifact/log allowance needs a
separate approved size. Do not silently use512MiB template cache or expand
baseline, copy prices, install a toolchain or pull/rebuild a large image.

Rollback: stop admission, cancel/drain owned active Jobs, stop only worker/Data
I/O, revoke/disable node and queue credentials/use grants through normal admin
workflow, allow60s lease expiry, verify no new admissions. Keep source data,
central results and receipts. Do not delete authority databases or assume
revoking a token instantly terminates already-running computation.

No step beyond draft/source/contract inspection was performed. Existing Max
intent selects the public topology; it does not by itself authorize production
configuration reload, new credential issuance, enrollment or network changes.

## Implementation follow-through

The default composition now omits market entirely; real offline config rendering,
recorded-public RPC/native-plan tests, source-root mapping and source-owned
metadata preparation are implemented. See the [fixed release and results](leomax-execution-implementation.md).
The earlier market-interpolation limitation is resolved. External authority,
credential/network and persistent-deployment operations remain unperformed.
