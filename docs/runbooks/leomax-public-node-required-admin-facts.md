# Required operational facts: current public node admission

2026-12-03 check, base `a210068e7`; [receipt](../audits/443-public-node-operational-metadata-check-2026-12-03.json).
The actual app-managed CLI is configured to the correct public Manager.
`server inspect --json` exited1: authentication required. No login/config change,
Keychain/token inspection, host fallback, endpoint probe or production operation
was attempted. The CLI command exists; this is not proof of a protocol/version
failure. The last **measured** build remains `a69d6b...` on2026-12-02, not tonight.

Implementation and the11KB fixed artifact are already complete; see
[release](leomax-execution-implementation.md). Do not repeat the eight-stage trial.
The next step is one bounded nonsecret metadata packet from an already authorized
operator, or restored normal **read-only** Manager access. No secret export.

| Needed fact | Normal owner/interface | Precise next action if absent | Impact requiring approval |
| --- | --- | --- | --- |
| Current `remote-main` build, source/overlay receipt, execution APIs | Existing authenticated `server inspect --json` and declared operator deployment receipt | Obtain normal read-only access or operator-supplied current receipt | Read only; no reload just to inspect |
| Verifier configured/enabled, issuer/audience and confidential client ID | Manager's declared runtime configuration metadata; identity administrator | Reuse existing execution verifier receipt; if none, provision the normal restricted verifier and configure its secret-file mount | New confidential verifier and Manager config/reload need explicit admin/deployment approval |
| Existing LeoMax client enabled, exact node claim, Manager/verifier audiences, `tr:execution:node` scope | Identity administrator's client metadata, existing protected deployment receipt | Reuse matching client; if absent, existing `keycloak_execution_client.provision` creates a new restricted node client without rotating an existing verifier | New credential issuance/file delivery; do not use a browser, user token or isolated fixture identity |
| Node/source `use` grants for intended submitting owner, exact installation refs | Normal Keycloak resource-policy owner and authorized node/source directory | Confirm exact grants; grant only selected node/installation if missing | Explicit resource authorization; registration alone grants nothing |
| Actual broker host/port/TLS/vhost/prefix and exact target-queue ACL | Existing server `access`/`network` declarations plus broker operator's nonsecret configuration | Confirm already approved private route and scoped queue account; if absent, propose named listener/route/ACL change | Broker account/ACL and any private routing/firewall change require explicit approval; never expose public5672 |
| LeoMax private route exists and covers that broker | Declared server/network inventory and existing approved deployment receipt | Supply only peer/route metadata, no WireGuard key; if no route exists, select an explicit private transport change | No new VPN/peer/NAT/firewall operation is authorized here |
| Current source owner/installed bundle/member/fingerprint and selected T/TL physical coverage | Normal source owner; implemented offline preparation command on readonly D data | Prepare small inventory/descriptor using the actual node package; keep missing rules as missing | Local metadata prep only; no price migration or upload |

A usable packet contains `observed_at`, Manager ID/build/effective source,
verifier/client IDs with enabled/configured booleans, issuer/audiences/scopes,
node claim, exact granted source refs, broker protocol/host/port/vhost/queue-prefix
and ACL pattern, plus whether an already approved private route exists. It must
not contain passwords, tokens, private keys, secret values or full environment.
Credential **file presence** may be reported; contents must not be read/exported.
Configuration presence is not a live token/Job authorization test.

Once those facts are available, compare the exact current source with the pinned
compatibility tests, finalize the truthful deployment ref and queue, and request
only the named missing administrative operation. If verifier, node identity,
source grants and broker path already exist, no new authorization-policy or
network/firewall change is necessary: only explicitly approved persistent
worker/Data I/O start, reversible registration and the named first remote Job.
If they do not exist, report the exact missing rows above; do not silently fall
back to broad grants or another Manager. The compute-only role still requires
no inbound LeoMax port or market API, and keeps D data readonly.

No actual current configuration/route/grant is claimed from historical templates.
This check stops at the legitimate access boundary; it does not ask to change
that boundary or start another experiment.

## Superseding authenticated check, 2026-12-04

The user authorized self-sign-in and the agent completed both browser and normal
CLI device login. The earlier authentication-required observation is historical,
not a current unresolved login prerequisite. See [current authenticated facts](leomax-public-current-facts-2026-12-04.md).
Identity/network/services/dispatch/node-directory metadata were obtained; exact
node client/verifier, broker private route and source grants are not exposed by
those declarations. No host fallback or control change was made.
