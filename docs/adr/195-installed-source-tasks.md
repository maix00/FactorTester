# ADR 195 — Source-owned tasks on the existing Job pipeline

Status: accepted for #443 local implementation; not deployed.

## Context

The v16 eight-class candidate monitor was exercised through a test-only executor
mapping. The production default executor did not register that mapping. The
existing Job dispatcher schedules planning and outbox delivery, but has no
calendar recurrence. A fund-specific daemon would duplicate both ownership and
Job/evidence infrastructure.

## Decision

An installed research data-source bundle may declare bounded `tasks` in its
private `research-installation.json`. The trusted local installer owns command,
working directory, input hashes and output filenames. HTTP exposes opaque task
refs, installation identity, source revision, label and research timezone only;
it accepts a ref, business date and explicit supported clock-simulation flag.
No uploaded commands, paths or user-supplied owner claims are accepted.

A normal service worker publishes source-task capabilities with its existing
heartbeat. The Manager/business API at `/api/test-authoring/source-tasks` lists
only the authenticated owner's online offers. `/runs` creates an ordinary Job;
the existing planner, dispatch envelope, default process executor and artifact
repository execute and retain its immutable evidence. Exactly one online source
owner must match. Definition/input revisions are checked again before execution;
changed inputs fail the frozen Job rather than silently substituting data.

V1 binds first-party service workers sharing this Manager's Job authority.
Remote execution-node registration/protocol is unchanged: a similarly named
remote path is never an alternative installation. Future remote support must
carry the same exact source/task binding through that existing protocol.

`/schedules` records an explicit authenticated user's persistent daily mandate in
the same Job database. Its stable issuer/subject and exact installation locator
are retained, not a browser token. The existing dispatcher loop checks at most
100 due mandates per tick, at least 60 seconds apart. It submits normal Jobs
using the established background-owner contract without altering owner guards.
The mandate follows accepted revisions of that same installed source; timezone
changes require explicit rebinding. Offline/removed/ambiguous sources wait.
Disabling by owned schedule ID works even when the source is offline; already
submitted Jobs retain normal cancellation semantics. There is no new scheduler
service, approval gate, source fetcher, second Job authority or fund task engine.

Job identity binds issuer/subject/owner, frozen source/task definition, business
date and simulation flag. Repeated submission reuses the same Job, including a
terminal result. New dates or accepted revisions create distinct Jobs. Outputs
are hash-addressed through existing artifact storage. Re-evaluation of an aged
candidate snapshot produces downgraded new evidence, never rewrites its old
result. The source is responsible for economic/capture/PIT semantics and
category-specific comparisons; the platform does not manufacture historical
availability or predictive qualification.

## Resource and trust boundaries

Installed commands are trusted connector code, not an untrusted-code sandbox.
Their worker/container limits still apply. This adapter bounds timeout to 300s,
command log to 1MiB, inventory to the existing 256 installations/64KiB metadata,
32 tasks per installation and each result to 16MiB. Commands run without a shell,
with cancellation and pinned-input checks before/after. Private diagnostics stay
in owned state; public output omits configured source host-path fields. Listing
reads metadata only, never imports a provider or loads product rows.

Local acceptance uses the existing positive identity-provider fixture and direct
normal dispatch (no executor injection). It does not certify live Keycloak,
AMQP, CouchDB, remote leases, production registration or deployment. Those stages
remain independently required before a production release claim.

## Alternatives and rollback

Reject a fund-specific monitor/cron daemon and browser command upload. A fully
remote connector-task protocol is deferred until its exact source-owner binding
can be exercised. Revert the #443 commits to remove API/default registration and
dispatch tick; retain Job artifacts and the additive schedule table. Disable
mandates before removal. No data-source files or prior evidence are migrated.
