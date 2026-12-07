# Local multi-port Celery/RabbitMQ test harness

This harness runs one RabbitMQ broker, one dispatcher, and two target-scoped
workers for the `local-docker` deployment: one bound to service port 8000, one
to 8001.  The dispatcher owns the shared outbox -> broker loop; workers never
publish.

It is a development/test topology, not a production deployment.

Before starting, run the target preflight inside the worker image (it checks broker,
deployment/port, writable WAL directory, and executor availability):

```bash
python -m server.jobs.dispatch.preflight --check-executor --json
```

```bash
cp deploy/docker/job-dispatch/env.example deploy/docker/job-dispatch/.env
# edit .env: broker password, job DB path, state/data roots
docker compose \
  --env-file deploy/docker/job-dispatch/.env \
  -f deploy/docker/job-dispatch/compose.yaml \
  up --build
```

Routing:

```text
factortester.jobs.local-docker.8000
factortester.jobs.local-docker.8001
```

The two workers share one broker but never the same queue. A worker also
checks the message target before claiming, so a misbound consumer returns
`wrong_target` without touching the Job database.

Requirements:

- the base image must contain this checkout at `/opt/factortester/app`;
- `FACTORTESTER_JOB_DB` must point at the same SQLite Job database used by the
  local Manager;
- RabbitMQ management is bound to loopback only;
- `FACTORTESTER_NAUTILUS_EXECUTOR` must resolve to the approved Nautilus Job
  executor; otherwise tasks fail before claiming.

Inspect or requeue outbox rows without connecting to the broker:

```bash
python -m server.jobs.dispatch.cli status
python -m server.jobs.dispatch.cli show <job_id> <attempt>
python -m server.jobs.dispatch.cli retry <job_id> <attempt>
```

`retry` only accepts failed/dead rows and resets attempts; it does not bypass a
worker capability check.

One-host public acceptance (existing app image, isolated DB, fake executor):

```bash
FACTORTESTER_TEST_RELEASE_SHA=<full-sha> \
FACTORTESTER_TEST_DEPLOYMENT=public-test \
FACTORTESTER_TEST_PORTS="8000 8001" \
bash scripts/server/deploy_dispatch_test.sh
```

This starts an isolated RabbitMQ container, two target workers in the existing
app container, and runs the probe.  It does not touch the production Job DB or
Manager configuration.

Acceptance probe (isolated DB; the worker executor must accept the probe):

```bash
python scripts/test/job_dispatch_smoke.py \
  --db /tmp/dispatch-smoke/jobs.db \
  --broker amqp://factortester:***@127.0.0.1:5672// \
  --deployment local-docker --port 8000 --port 8001
```

It creates one queued probe per port, dispatches, and waits for terminal Job
state.  It is not a Nautilus performance run and must not be pointed at the
production database.

The target queue names are not a substitute for a shared Job database. A worker
on another server must never be given this server's Job DB path.

Shared input prerequisites: use the same host `FACTORTESTER_STATE_ROOT` and
Manager `FACTORTESTER_SERVER_ID` (control authority), `TR_EXECUTION_NODE_ID`
(execution installation identity), and `TR_SHARED_STORAGE_ID` (kernel/backing-file
cache domain) in the colocated business and dispatch Compose projects. Independent
nodes use distinct node IDs, including two independent nodes on one physical host.
Only processes sharing the actual kernel, backing files and trusted cache may
reuse a storage-domain ID. They resolve the cache to the same `shared-columnar`
directory with one resource policy; the cache domain does not identify a source. Container users must have
compatible numeric UID/file permissions; do not make the cache world-writable.
Workers must not mint a separate Manager identity. Client-owned sources remain
isolated and are not uploaded by this configuration.

This prepares cross-container cache reuse; it does not implement normalized
result caching, queue-aware lifetime management, or aggregate host RAM admission.
The cache byte limit bounds cached files, not process RSS. Docker Desktop
containers and native macOS processes do not share one kernel page cache.
See ADR-187 for pending work and acceptance; no containers are started by this change.

These Compose projects still describe local execution. They do not enable remote
workers: remote nodes must use authenticated Job/input/result transport through
the existing authority and queue, never mount a Manager SQLite file. Bundle
installations differ by node even when their package/version is equal. RunSpec
Bar requirements are portable; exact installation selection belongs to the
ExecutionPlan. See ADR-188 for compatibility and remaining routing work.


### Supplemental Jobs queued before outbox dispatch

Run inspection against the owning Manager's SQLite database. Supply the
verified owner, the job's recorded deployment and the worker's current service
port. The default command opens the database read-only and returns one page of
Job IDs, attempts, previous coordinates and eligibility decisions.

```bash
python -m server.jobs.dispatch.cli reconcile-supplementals \
  --owner '<principal>' --deployment '<deployment>' --port '<port>'
```

Use `next_after` as `--after` to inspect the next page. After reviewing the
mapping and backing up the database under the deployment's data repair process,
use `--apply-job '<job_id>'` to reconcile one reviewed attempt. The repair
rechecks the frozen inputs and the worker's current heartbeat before inserting
the pending outbox entry. It preserves the frozen Job payload and attempt.
After reconciliation, monitor the existing outbox and Job status.

## Manager-owned dispatcher with an existing broker and execution nodes

`compose.dispatcher.yaml` is the separate, publisher-only deployment contract.
It reuses a qualified application image (`pull_policy: never`), the already
configured broker URL/queue permissions and one existing external control
network. It creates no broker, worker, Manager, database, port binding or network.
The central Job DB parent directory is mounted at `/control-jobs`; it must be
exactly the Manager-owned database, with its WAL siblings. Never mount this
central database on a remote execution node. The publisher needs no user token
or execution-node OIDC secret; keep the existing broker URL in an owner-only env
file and do not print rendered Compose output containing it.

Set `TR_DISPATCH_IMAGE`, `TR_BROKER_URL`, `TR_CONTROL_JOB_DB_ROOT`,
`TR_CONTROL_JOB_DB_NAME`, `TR_CONTROL_DEPLOYMENT_ID`, `TR_CONTROL_SERVICE_PORT`
and `TR_CONTROL_NETWORK`, `TR_CONTROL_RUNTIME_USER` and `TR_DISPATCH_RUNTIME_SETTINGS` to reviewed existing deployment values.
The readonly runtime settings must declare `data_dir: /control-jobs` and the
exact `sqlite_db_path: /control-jobs/<actual Job DB basename>`; no price-source
paths, user tokens or secrets belong in this file. The dispatcher
uses normal planning/outbox claims and publisher confirms. Startup also recovers
expired leases, and the loop checks registered source-task schedules: inventory
pending Jobs, leases and schedules before activation. A ready worker alone does
not establish that a dispatcher is running.

Before activation, render privately, verify the image ID and database identity,
check available host resources, then run the existing
`server.jobs.dispatch.preflight --json` in a one-off container with this contract.
It has a 256 MiB memory/no-swap limit, 0.5 CPU, 64 PIDs, readonly root and 16 MiB
tmpfs. Observe actual memory/OOM and confirm the owner-authorized Job completes
and selected central attachments read back with matching hashes. These limits
qualify the publisher only, not the compute workload. Roll back by stopping and
removing only this new dispatcher service, retaining its configuration, the
central DB, original queue permissions and all Job evidence. No new image build
or database migration is required.

Run the dispatcher as the existing Manager business UID:GID that owns the Job
DB directory and WAL files. Do not chmod that directory or grant root DAC
capabilities: a failed write-access preflight must be fixed by the correct
existing runtime identity. The image Manager entrypoint normally selects its
business user; the dispatcher deliberately bypasses that entrypoint.
