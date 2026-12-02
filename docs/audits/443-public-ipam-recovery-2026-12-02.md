# Public control-plane recovery and bounded follow-up

The configured control PostgreSQL endpoint was occupied by CouchDB. Both joined
the same private Docker network, whose allocator could issue PostgreSQL's .3
while that container was stopped. Docker reported Address already in use and
Manager's configured database socket refused connections. Manager HTTP health
alone did not identify that business failure.

The user authorized recovery, deployment and acceptance. All 449 server-scoped
Jobs were inventoried under the same authenticated public principal, including
pagination and unique refs: none active. The ref/status SHA-256 is unchanged
after recovery. No Job, report, account, node or trading configuration was
rewritten for this operation.

## Applied configuration

Both existing /29 networks now allocate dynamic consumers from their .4/30
ranges. The existing .2 Manager and .3 PostgreSQL security-bound exceptions
remain outside those ranges; PostgreSQL listen/HBA and WireGuard rules were
preserved. CouchDB, RabbitMQ and Keycloak use DNS aliases and dynamic addresses.
Their independent identity/database/execution-control networks were retained.
No PostgreSQL TCP or CouchDB port was published, and no peer/VPN permission was
added. This follows Docker's documented
[static-address exclusion from dynamic allocation](https://docs.docker.com/reference/cli/docker/network/connect/#network-implications-of-stopping-pausing-or-restarting-containers).

The first network cutover exposed another lifecycle dependency: old CouchDB's
HostConfig.NetworkMode referred to the removed network ID. Reconnecting its
endpoint could not restart it, and the initial rollback hit the same condition.
The failed receipt is retained under server recovery directory
`443-ipam-20261202T081050Z`; it is not rewritten as success. CouchDB was recreated
with the same immutable image, environment, hostname, data/config binds and
resource limits, using the network name. Its stopped original remains retained
with automatic restart disabled. The final cutover and accepted receipts are
under `/opt/factortester-container/recovery/443-ipam-20261202T081926Z`.

An early restart assertion also compared ordered Docker Mounts arrays and
reported a false difference. Comparison by destination confirmed unchanged
mount semantics. The corrected acceptance was rerun and produced a passing
standalone receipt; no identity/volume check was removed.

## Backup and real acceptance

- Original PostgreSQL cold archive on the owner's Mac: 1,334 files, every file
  verified against stable source hashes, 17,591,728 compressed bytes. The private
  backup directory is recorded separately from Git evidence.
- Final server cold copies were verified before cutover, preserving file
  ownership, mode and content; no original volume or CouchDB directory was
  replaced. A new 494,058-byte PostgreSQL logical backup also passed the normal
  restore-check into a disposable database with 11 tables. This does not claim
  a separate full CouchDB cold-copy restore drill.
- Actual Manager credentials completed a read-only TLS PostgreSQL query.
  The authenticated device API returned PostgreSQL-authoritative data for eight
  devices, with the same ref/enabled set after restart. The same Keycloak
  principal and roles remained valid; anonymous Manager device access and
  anonymous CouchDB object access returned 401.
- With PostgreSQL deliberately stopped, CouchDB restarted into the dynamic
  range and did not claim .3. Original PostgreSQL then started healthy. A newly
  created disposable attachment retained the same SHA-256 across the real
  CouchDB restart; only that test database was removed. Existing CouchDB
  document reference inventories are byte-identical before and after cutover.
- A normal Compose dry run, followed by a real repeated apply of the reviewed
  running deployment model with corrected IPAM, passed. Application environment
  matched the existing containers; no build, pull, container recreation or
  process restart occurred in that repeated apply. All five services retained
  their container/image/start identities. Keycloak and RabbitMQ processes were
  unchanged during the store restart test.

[Machine-readable evidence](443-public-ipam-recovery-2026-12-02.json) records the
raw receipt hashes, refs, backup checks and version boundaries. A later idle
sample showed Manager 409 MiB, CouchDB 80.92 MiB and PostgreSQL 17 MiB; it is not
a workload peak or a production load test.

## Publication and remaining boundaries

Only five network configuration/test/ADR files were integrated and pushed:
feat `68a9b142085ac96c65203084b1dcd5583fc27c62`, main
`2adc3bad30c201a36f699065bd88a81be74b2bde`. Both integration/push gates passed
78 focused tests. The published changes were merged back into #443 at
`21d545e5a`; the task's newer implementation and single equivalent regression
were retained when resolving duplicate backport hunks. Its focused public,
selector and queue suites then passed 127 tests. The temporary integration
branch/worktree and only its generated Python caches/clean source checkouts
were removed without forcing deletion.

The running application remains `a69d6bbaa7bfc4893da8199578ce0772b06da23d`.
No application or vendor file changed in this publication; the network
configuration is applied and tested independently. No wheel or image rebuild
was needed. Do not mistake this small publication for integration of the
remaining #443 migration. The accidentally selected broad suite was interrupted
and contained untriaged failures; no full-suite pass is claimed.

LeoMax's subsequent image admission failure was independently traced to
containerd ID/size semantics. The [revised runner](../runbooks/leomax-queue-image-admission.md)
verifies raw manifest/config SHA-256 and RootFS diff IDs, distinguishes classic
virtual size from manifest/config/compressed content bytes, and preserves the
original filesystem budget. Its isolated tests and real public registry
metadata checks pass; Windows execution of that revision is still pending.

The CLI source's isolated Keychain fallback/read/write/clear issue was fixed
separately in #443, with 24 focused and 75 commit-hook tests passing. The signed
installed App was not replaced. Its temporary OAuth revocation returned an
error, so server-side revocation is **not confirmed**; the native session file
and whole temporary credential directory were removed, and shared Keychain
items were left untouched. Protected noncredential acceptance metadata remains.

Fund handoff checksums and an actual platform observation are recorded in the
[observation receipt](443-fund-handoff-observed-2026-12-02.json). All 240 row
availability clocks remain unknown. Snapshot creation/observation is not
silently substituted for historical publication. Product relations, non-Bar
binding and the real factor Job remain unfinished; no new research approval
gate or duplicate infrastructure was introduced. Web display should follow
visitor device time zone unless explicitly selected; research clocks, exchange
sessions, raw timestamps and date-only values are separate. That UI-wide change
was not implemented during this production recovery.
