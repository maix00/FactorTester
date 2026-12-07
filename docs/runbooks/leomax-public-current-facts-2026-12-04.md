# Public node admission: authenticated current facts, 2026-12-04

The user explicitly authorized self-sign-in. The agent completed normal browser
login and the matching device authorization for the app-managed CLI; no request
for the user to click consent again. Both were the same public Manager/realm and
existing principal/permissions. The password was entered only into that trusted
login page, never a CLI argument/log/password grant. No browser cookies were
exported to the CLI. [Result](../audits/443-public-node-authenticated-read-2026-12-04.json).

The CLI initially lacked platform certificate trust through its proxy path.
An existing Keychain certificate was verified with the platform SSL policy for
the exact host and used as a process-local CA, with process-local NO_PROXY for
that same host. Normal TLS verification stayed enabled. No newly fetched
certificate was trusted and no system trust/network setting was changed.

## Current measured facts

| Normal read interface | Observation | Limit |
| --- | --- | --- |
| Manager identity | `remote-main`, public main role, organizationGTHT, service8000,7998/7997 endpoints | No exact current Docker image/revision label field |
| Published service list and browser management page | main/head`a69d6bba`, port8000, runningtrue, daemon_runningfalse | Published service metadata, not a fresh Docker process/image inspection |
| Dispatch targets | `factortester.jobs.remote-main.8000`, worker_onlinefalse | Reported queue target state; not proof the host process is stopped or why |
| Authorized execution targets | HTTPsuccess, zero targets visible to this principal | Does not prove no configured clients or no grants globally; no active eligible target was exposed |
| Server network declarations | no internal server addresses/targets; public endpoint correctly declared | Does not prove a WireGuard peer/broker path absent on the host |
| Management access | empty declaration | No authoritative operator method/script is supplied; do not guess a host credential/transport |

The normal CLI used temporary endpoint-scoped state, not another session. The
execution-target read used the normal Manager client with that same own session
because the installed CLI lacks a dedicated node-directory command. No raw
credential was printed or copied into evidence. Only five allowlisted safe JSON
responses are saved under `.artifacts/acceptance/443-public-node-authenticated-read-20261204/`.
Listing can refresh existing projections; it is not represented as a pure DB
snapshot. No service, permission, deployment or registration action was issued.

## Concrete next administration packet

Self-login is complete; do not use the older authentication-required note as a
current blocker. These missing facts are not exposed by the permitted projection:

1. **Declared host operator metadata**: an authorized operator supplies/updates
   the server's normal nonsecret management-access declaration, or provides a
   current deployment receipt with exact Manager build/tree and execution
   verifier configured/enabled booleans, issuer/audience/client ID. No secret
   values or full environment. The selected Manager remainsremote-main.
2. **Identity/resource administrator**: confirm whether the normal LeoMax node
   client already exists, its enabled/node/audience/scope metadata, and the
   intended user's exact node/source `use` grants. If absent, separately approve
   the existing restricted provisioner and grants. Zero targets is not evidence
   authorizing credential replacement or broader permissions.
3. **Broker/private-network operator**: supply the existing approved host/port,
   TLS/vhost/prefix/queue ACL and LeoMax route metadata. If those already work,
   worker/Data I/O-only needs no inbound LeoMax port or firewall change. If not,
   approve only the named private listener/route/ACL adjustment, never a public
   AMQP port or an unrelated database tunnel.
4. After those confirmations, authorize the prepared persistent two-service
   deployment, reversible lease registration and named first remote Job. Existing
   implementation/release artifacts remain ready; no isolated-chain rerun or
   native/image rebuild is required to obtain this metadata.

These are bounded administrator actions, not a new research/TrialPlan gate.
No grant, credential or network change is assumed from successful user sign-in.

The temporary CLI refresh session was revoked through the reviewed endpoint-scoped
routine after the reads; its generated directory was removed. No shared Keychain
logout path was called. The normal browser session was not logged out. Future
required sign-in can again be completed by the agent under the user's existing
authorization; do not repeat the earlier user-consent handoff unnecessarily.
