# Nautilus Celery worker runbook

## Required environment

```text
FACTORTESTER_BROKER_URL=amqp://...
FACTORTESTER_JOB_QUEUE=factortester.jobs
FACTORTESTER_JOB_DB=/data/sqlite/research-jobs.sqlite
FACTORTESTER_DEPLOYMENT_ID=<deployment>
FACTORTESTER_SERVICE_PORT=<port>
FACTORTESTER_COUCHDB_URL=http://...
FACTORTESTER_COUCHDB_DB=ft_objects
FACTORTESTER_COUCHDB_USER=...
FACTORTESTER_COUCHDB_PASSWORD=...
```

The `CACHE_DB_PATH` in the worker wrapper must point at the factor library
used by `factor:v2` records; it is separate from the Job database.

## Start

```bash
celery -A server.jobs.dispatch.worker_app:app worker \
  --hostname "nautilus@%h" \
  --pool=prefork --concurrency=1 \
  --prefetch-multiplier=1 \
  --max-tasks-per-child=1 \
  --loglevel=INFO
```

Queue binding is `factortester.jobs.<deployment_id>.<service_port>`.

## Health checks

```text
GET /api/dispatch/overview
-> workers / outbox / dead
```

RabbitMQ:

```bash
rabbitmqctl list_queues name messages consumers | grep factortester
```

## Known failure: empty report_ref

If a Job succeeds but `report_ref` is empty:

1. check **all** workers on the queue;
2. stop any stale worker started without CouchDB env;
3. ensure only correctly configured workers consume the queue;
4. rerun the Job or retry the Nautilus Job from its frozen plan.

A stale worker without CouchDB env can consume the message and produce a
valid engine result with no report.

## Retry

```text
Nautilus Jobs retry from the frozen execution_plan.
Legacy backtests without a plan return 409.
```

## Shutdown

Stop workers gracefully; queued outbox rows remain durable.  Do not delete
`/data/job-results` until CouchDB report verification passes.


Native replay uses a locked scratch directory inside the owning Job directory.
Normal exit removes the working files. If a worker is killed, the lock is
released by the OS and the next explicit retry on that node reclaims its
unfinished files. A retry fails while another worker still holds the lock.
Completed reports and factor artifacts are promoted out of scratch before
registration, so a later retry preserves them.

Cancellation is checked around catalog staging, factor preparation, replay,
and report publication. When the worker uses the Data I/O socket, both the
Rust precompute and trading passes also check cancellation between Arrow
handles, with repository polling throttled across all streams. A cancelled
pass closes its readers and discards unregistered scratch artifacts. In the
direct Nautilus Catalog path, a running native call completes before the next
checkpoint.


## Isolated real-worker acceptance

GTHT declares `celery==5.6.3`. Build both alpha and the composed Nautilus extension
before validating a changed gitlink. Use dedicated localhost RabbitMQ, CouchDB
and Keycloak instances, an installed Local Bundle with T/TL data, and a new
temporary output root.

```bash
conda run -n GTHT python -m tests.benchmarks.verify_native_celery_job \
  --t-tl-window 2024-02-19T06:30:00Z 2024-02-21T02:30:00Z \
  --trading-start 2024-02-19T07:00:00Z --root /tmp/native-job-check \
  --broker "$LOCAL_ACCEPTANCE_BROKER_URL" --couch-url "$LOCAL_ACCEPTANCE_COUCH_URL" \
  --credentials-file /tmp/local-acceptance-credentials.json --family-mode mixed
```

The credentials file contains `username` and `password` for the isolated
CouchDB, and an `identity` object with the following fields.

- `issuer` identifies the loopback Keycloak realm.
- `owner_subject` is the UUID of the isolated realm's test user `alice`.
- `client_id` and `client_secret_file` identify the service account with `uma_protection`.
- `admin_client_id` and `admin_client_secret_file` identify the separate
  service account that resolves the report owner in Keycloak.

Restrict the credentials file and both secrets to the fixture operator.
`group` and `threshold` modes verify separate Jobs.
The tool starts/stops only its worker, removes only its unique queue, retains
Job DB/reports/receipt, and verifies the terminal Job plus report attachment
hashes. The caller manages the lifetime of the three isolated services. The verifier uses
normal broker delivery and the real default executor, not eager Celery or mocks.

For a long window, set `TR_MAX_INPUT_BARS` to the intended combined signal
and execution Bar ceiling when launching the verifier. It forwards that ceiling
to the isolated worker. The default is 1,000,000 Bars. To reproduce the high-turnover T/TL memory
workload, set `TR_MAX_INPUT_BARS=2000000` and use
`--t-tl-window 2024-01-01T00:00:00Z 2026-05-28T00:00:00Z
--family-mode threshold-quantile --diagnostic-only --minimum-bars 1151700
--minimum-orders 148278`. The Job freezes separate close-to-close entry
and open-to-open exit signals with 0.8 and 0.6 cross-sectional quantiles.
The diagnostic exercises the high-turnover workload starting at the available
data boundary. For a formal performance run, supply sufficient data before
`--trading-start` to satisfy the frozen factors' warmup requirements.
Use a separate cgroup and output root for each factor mode.

For the Linux memory acceptance, run the same command in the isolated worker
container with a fresh cgroup v2 hard memory limit and add
`--cgroup-memory-mib 2048 --timeout-seconds 300`. Use a 2 GiB hard limit
with swap disabled, for example Docker `--memory 2g --memory-swap 2g`.
The verifier checks the configured limit and worker membership, confirms the
terminal Job ran in that worker, then records `memory.peak` and the deltas in
`memory.events`. It fails if the limit changes, swap is enabled or used, the
peak exceeds the limit, or the OOM counters increase. The cgroup measurement includes the
verifier and other processes in that group. Measure separate data services in
their own cgroups. A process RSS measurement alone does not verify this limit.
It validates frozen-plan execution, not HTTP authoring/planning or exchange rules.

On 2026-11-18, the full-window precomputed T/TL diagnostic ran on Linux
amd64 under Docker Desktop on macOS arm64. It reused the existing native
wheel and used a separate Data I/O socket service with a 512 MiB limit.
The Job succeeded and generated its report with 1,151,700 Bars, 22 execution
routes, 147,390 strategy publications and 148,278 orders. The worker cgroup
reached 2,147,483,648 bytes, recorded 1,050 max events and zero OOM or OOM-kill
events, and used zero swap. This was one run with uncontrolled host page cache.
The verifier stopped at the 1,154,130-Bar requirement, before external
attachment readback or issuing a qualification receipt. A bounded scan of the
timestamp columns checked the raw Parquet hashes against all 22 physical catalog
receipts. The prior baseline included exactly 135 rows after the frozen final
session cutoff in each of 18 expired contracts, a total of 2,430 rows. The current
verifier uses the executable-Bar floor above and checks that no fill occurs
after the frozen final session of its contract.


For the execution-node topology, mount the isolated Data I/O socket in the
worker container and add `--data-io-socket /data-io/data.sock`. The verifier
checks readiness before creating the Job and checks the input transport in
the terminal result. Run once per factor mode with `--factor-mode incremental`
and `--factor-mode precomputed`. Use a fresh worker cgroup and output root for
each run so the recorded peak belongs to that mode. Give the Data I/O service
read-only access to the staged Catalog paths at the same mount points.


### Partitioned-search acceptance

Add `--complex-match` to the isolated worker command to exercise the compatibility
DSL Where predicate, a causal inner 3-minute SignalAlign, `scope_bars(120)`, an
independent `lookback=60`, and a 30-minute family signal. Run mixed/group/threshold
as separate Jobs with fresh output roots. The acceptance verifies one Actor/five
CSE nodes, identical output slots across consumers, zero Python factor callbacks,
post-signal fills, native closed positions (no offsetting HEDGING accumulation),
and all CouchDB attachment hashes. It does not certify official instrument rules
or original-paper economics. Previously successful transport-only receipts do
not establish correct HEDGING inventory; use the strengthened acceptance.

Long stress uses `bench_shared_strategy_long_replay --complex-match`. Stage in a
separate process; use the same base price cycle when comparing lengths. A 2,000
Bar cycle and a 10,000 Bar cycle can generate very different numbers of orders.
The new 10,000-cycle baseline exposed missing native position routing; compare
unchanged inputs and matching final orders/positions, not only elapsed seconds.
See [measurements and limits](../audits/alpha-rust-entrypoints-2026-10-27.md).
