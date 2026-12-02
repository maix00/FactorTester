# TradeResearch follow-up after the real-factor Linux pass

## Verified LeoMax evidence

The two raw receipts under the ignored acceptance directory passed exact SHA-256
and semantic/resource checks. Their hashes and the derived evidence are retained
in [the verified record](443-leomax-real-factor-verified-2026-12-02.json).
`verify_leomax_factor_receipt.py` independently compares the embedded and
standalone probe, immutable runtime, modes, original baseline, arithmetic of
each storage sample, cgroup bounds, cache scope/cleanup and acceptance boundary.
Its focused regressions reject altered orders, scope, raw bytes, OOM, baseline
and sample charges. This is a genuine Linux non-trading two-mode factor pass:
60 Bars, 30 slices, zero orders, initial two NaNs, identical trace, 539,222,016
bytes peak memory and 2,266,129,355 bytes observed cumulative disk peak. It is
not full trading, real-time adjustment, broker or report-store acceptance.

The next executable material is the
[queue-image admission runbook](../runbooks/leomax-queue-image-admission.md).
The 20,480-byte archive is
`.artifacts/acceptance/443-leomax-queue-image-admission-2026-12-02.tar`, SHA-256
`bcfbc1a36ae308d63923e90654da92abc222e7111480714ae4d7e3bd3f7ae48a`.
It contains only the stdlib host script, instructions and checksums. No private
data, credentials, wheels or production source payload. The queue/identity
image acquisition remains to be executed on LeoMax; it is not a broker test.
No new service/image was started/pulled on this Mac or on production.

The two physical contract schemas in the successful receipt contain both
`settlement_price` and `pre_settlement_price`. Earlier term-structure table
absence must not be generalized to every source. Presence does not prove finite
values, actual daily coverage or publication timing. Those checks and full
historical rules/physical-roll coverage are still required before trading.

## Public control-plane incident, observed 15:40 Asia/Taipei

The initial [release preflight](443-public-release-preflight-2026-12-02.md)
correctly observed the stopped control PostgreSQL container. A subsequent
`docker exec` environment-only check showed no control URL, but that process
does **not** inherit changes exported by the entrypoint into the live Manager.
It was insufficient to conclude that the deployed Manager has no control DB.

A bounded `/proc` read inside the existing Manager container identified the
actual Manager PID 77 and its `--state-root /state`. It projected only safe
configuration facts: that process **does** have a PostgreSQL control URL with
host `172.30.185.3`, port 5432. No persisted `/state/control-database.json`
exists. No raw URL, credentials, complete command line or environment was
printed or saved. The main entrypoint exports startup configuration; this is
why checking Docker image/container environment alone was misleading.

Docker inspection confirmed Manager private-network address `172.30.185.2`;
the stopped control database remains attached to that same declared network
but has no assigned address while stopped. The running Keycloak database is
on a separate identity network at `172.18.0.2`; do not substitute it. A single
two-second TCP connection to the already configured control endpoint from the
Manager namespace returned ConnectionRefusedError, errno 111. This was not a
network scan or a database login. Source shows Manager initialization is lazy,
so a healthy HTTP process does not establish control-plane business readiness.

No database or application was restarted. Before any recovery/cutover, inspect
the existing control volume, bounded startup failure logs and usable backup;
retain the original volume/image and establish rollback. Do not initialize an
empty replacement database, repoint at identity PostgreSQL, remove the control
release checks, or claim successful deployment/business acceptance. The prior
normal-publication authorization remains recorded, but this new dependency
failure must be resolved as a concrete recovery operation before activation.

### Concrete startup failure: conflicting private-network address

Further Docker inspection establishes the immediate startup failure:
`failed to set up container networking: Address already in use`. The control
container has restart policy `unless-stopped`, restart_count 0 and retains
the existing named data volume `factortester-postgres-control-v2`. Its requested
static addresses are `172.30.185.3` (private) and `172.30.186.3` (transport).

The actual private `/29` network has no dynamic IP range configured:

| Endpoint | Actual private IPv4 |
| --- | --- |
| Manager | 172.30.185.2 |
| CouchDB | **172.30.185.3** |
| RabbitMQ | 172.30.185.4 |
| Keycloak | 172.30.185.6 |

The transport network currently has only Manager at `172.30.186.2`.
Thus CouchDB occupies PostgreSQL's declared static address. This directly
explains the Docker startup error; repeating PostgreSQL start without resolving
the conflict cannot succeed. It is not evidence of database corruption. The
current standalone public CouchDB Compose joins the external private network
without an explicit IP, while the main public Compose fixes PostgreSQL at .3.
Dynamic allocation/start order is therefore an architectural hazard; pinning
only the currently conflicting service does not prove every future dynamically
allocated service can never claim .3.

The live Manager's CouchDB URL uses DNS host `factortester-couchdb:5984`, which
is relevant to recovery: an address correction need not change its configured
URL. The currently unused private .5 is a candidate only after a fresh endpoint
check, volume/backup verification and review of all shared-network endpoint
constraints. Preserve CouchDB's bind-mounted data/config and PostgreSQL's
named volume. A controlled recovery would resolve the CouchDB endpoint
collision, start the existing PostgreSQL container and verify actual database
and user-level reads; it must not initialize a replacement database. Durable
prevention requires a tested allocation contract for **all** services sharing
this network (explicit endpoint addresses or a disjoint dynamic allocation
range), not an undocumented manual reconnect. Network recreation has a larger
outage scope and is not performed here.

The bounded last-120-line PostgreSQL log review contained older FATAL entries
and no new ready marker. No log bodies, SQL or secret bind contents were
printed. The container's networking error is the evidence for this startup
failure; old application log categories alone cannot establish data damage.

## Fund source handoff, read-only verification

The fund_scraper handoff for snapshot `62af8fffe51b320bb7ca` was read without
modifying that repository or its source data. CSV SHA-256
`bfc3522cffc1758c3c8fc6f883c176a7920c1af814dd03c654f9ef2d48a420aa`,
expected JSON and platform-loader receipt all match its evidence_checksums
manifest. Actual CSV: 240 unique product/date rows, four distinct share refs,
60 economic dates from 2026-09-01 through 2026-12-01. All 240 available_at values
are absent. The loader's reported success is source discovery/readback, not
platform catalog, point-in-time binding, ranking, IC or Job acceptance.

Consume these inputs in an explicitly retrospective exploration; do not invent
availability timestamps or call provider percentage growth a verified
reinvestment total return. The existing source-qualified DataColumnRef can name
extra columns, but the current BarOffer contract does not represent non-Bar
availability/observations. That missing boundary must be connected rather than
renaming NAV to futures CLOSE or adding another factor engine.

The source's four portfolio groups are provisional company/name groupings,
not proven official legal portfolio IDs. Generic parent/child product relations
must preserve relation kind, evidence/source, status and effective/available
clocks: share-of-portfolio differs from contract-of-futures-product. Unknown
legal parent identity cannot be silently promoted. Share identity, taxonomy
membership and configurable benchmark remain independent, versioned relations.
Use the existing [fund interface draft](443-fund-bundle-interface-draft-2026-12-02.md)
and ordinary Alpha/Job/evidence boundaries; no cross-repository write or duplicate
infrastructure was introduced during this receipt follow-up.
