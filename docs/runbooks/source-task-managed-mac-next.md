# Registered source-task AMQP + central readback: Mac next acceptance

2026-12-03, #443; **blocked before execution, not a service acceptance**.

## Bounded environment check

On clean `52b7e1637`, the existing Docker CLI `/usr/local/bin/docker` selects
`desktop-linux`. `docker info` and `docker ps -a` both exit 1; each was bounded
to six seconds and returned promptly. No RabbitMQ/CouchDB/Keycloak/BEAM/Docker
backend process was found by local process-name inspection. Native
`rabbitmqctl` and `couchdb` commands were absent. No endpoint/credential search,
network probing, daemon start, image pull/build or installation was performed.
The worktree filesystem had 90,255,980 KiB available (~86.1 GiB); this says
nothing about currently unavailable Docker image/volume space or cached images.

Existing local evidence remains valid, with its original boundary:
`56dfb497b` backend registration (normal hooks362 tests), `363225947` UI/real
source readback (hooks93 tests), `52b7e1637` records. Registered source-task
receipt SHA256 `0c63ab9f8bfa348a30e2a8502d2c876eeab76836b4e3aeef729aea34e41722c6`.
The real 290-row projection did not use AMQP or central authority. It must not
be relabeled now.

Static verification: `DispatchWorker` calls
`dispatch.report_publication.publish_retained_outputs` after **any** successful
ordinary Job, including `source_task`. The publisher checks artifact paths,
sizes/hashes and verified owner subject/realm issuer before the existing CouchDB
immutable report writer. No new publication adapter or relaxed owner check is
needed. This is source evidence, not an actual CouchDB pass.

## Exact execution contract once existing isolated services are available

Use a new, explicitly identified private fixture realm/database/vhost and owned
state directory, never the local organization Manager or production endpoints.
Validate actual Docker context/service ownership and cached immutable image
IDs/platforms before starting anything. If unavailable, missing an image or not
within limits, stop; do not pull/install/build under this plan.

Prefer the existing native Mac GTHT Python for Manager/worker and the source's
existing Mac `.venv` for its pinned command. A Mac virtualenv cannot be mounted
as a Linux executable. This avoids a new runtime image or native rebuild. Only
reuse isolated Keycloak/RabbitMQ/CouchDB service images if their actual cached
platforms are compatible; do not assume LeoMax's amd64 image identities exist
or are qualified on this Mac. If services must be published to the host, bind
only 127.0.0.1 on explicitly reserved non-production ports; this is a future
fixture setup, not a network change performed in this round.

1. Reuse the normal realm, audience, service identity, directory client and
   internal Manager admission configuration from
   [managed Job acceptance](leomax-managed-job-chain.md), in a new Mac-owned
   realm/state. Obtain a **real** token by its existing supported flow. Keep
   issuer/audience/owner checks intact. Do not use the offline verifier's
   positive identity stub. Create single-node system databases and a fresh
   private CouchDB database through the normal authenticated fixture setup.
2. Set existing runtime configuration from a private owned env file: broker
   URL/vhost/credentials, Job DB parent directory, deployment and service port,
   artifact root, bundle inventory, exact Keycloak issuer/client settings and
   normal admission; enable `TRADERESEARCH_COUCHDB_AUTHORITY=1` and configure
   `FACTORTESTER_COUCHDB_URL`, DB/user/password. Keep `TR_MANAGER_ENDPOINT` empty
   for the first-party local service worker. Do not print the file or tokens.
   Set queue prefix `tr443.acceptance`, deployment `source-8000`, port8000;
   worker target queue is `tr443.acceptance.source-8000.8000`.
3. Install the **existing** pinned accepted v16 source task definition into that
   owned inventory, with the new realm user's exact owner and unchanged real
   source inputs. The definition/command/output mapping is in
   `tests/benchmarks/verify_installed_closeout.py`. Reuse only its data/hash and
   definition assembly; **do not run its `configure()`/identity/direct-dispatch
   fixture**, which intentionally turns central storage off and uses memory://.
   The existing whole-chain `managed_job_probe.py` submits research `/api/runs`;
   it is not yet a source-task runner. A small normal-mode driver adaptation is
   required when this environment is ready: replace that probe's source setup
   and submission with this installed definition and the formal source-task API,
   keeping real login/admission, process orchestration and independent readback.
   Do not claim an existing one-command source-task E2E runner.
4. Start the ordinary Manager/backend with its existing owned ManagerState
   setup. Start the existing dispatcher and default Celery worker from the
   GTHT checkout, with the same private env and existing one-job limits:

   ```sh
   python -m server.jobs.dispatch.preflight --check-executor
   python -m celery -A server.jobs.dispatch.worker_app worker --pool=prefork \
     --concurrency=1 --prefetch-multiplier=1 --without-gossip --without-mingle \
     --without-heartbeat -Q tr443.acceptance.source-8000.8000 --loglevel=WARNING
   # Separate owned foreground process, same environment:
   python -m server.jobs.dispatch.service
   ```

   The preflight flag was verified against the current parser; no shell command
   above was executed in this blocked round. Require an actual
   authenticated AMQP connection/listener, live exact source-task offer and
   matching owner. Erlang ping alone is not readiness.
5. Through the normal authenticated Manager HTTP client, GET
   `/api/test-authoring/source-tasks`; require exactly the expected installation,
   definition ref and source version. POST `/api/test-authoring/source-tasks/runs`
   with `{"task_ref":"<returned exact ref>","as_of":"2026-12-03"}`.
   Require202, then same request200/reused and identical Job ID. No direct Job
   insertion, planning/dispatch handler calls or injected executor. Poll normal
   owner Job API until terminal, with a 120s bound; preserve failed stages.
6. Require actual planning/execution queue receipt and distinct worker PID,
   succeeded Job with nonempty `report_ref`, frozen source/task/owner issuer and
   subject, unchanged source hashes, four retained outputs and the expected
   290/96/138/56 evidence. Stop worker/planner, move only the owned local output
   directory aside without copying/deleting it. Restart only the private CouchDB
   with its original owned volume. Obtain a fresh real token in a separate
   reader process; use normal owner Job/result/artifact APIs and verify every
   manifest/attachment hash without local output fallback. Keep all raw receipts
   and source files. Remove only this attempt's processes/containers afterward.

## Admission estimates and stop conditions

Reuse the existing managed acceptance ceilings: Keycloak2560 MiB,
RabbitMQ512 MiB, CouchDB512 MiB, Manager/backend/worker/reader aggregate2048 MiB,
monitor32 MiB: **5664 MiB total / 2 CPU**, below5808 MiB. Container limits are
hard; a native Mac process-group memory estimate is not a cgroup guarantee.
An owned supervisor must measure aggregate RSS and terminate at its2048 MiB
allowance; this is a precondition for running the host variant. Require host
headroom for the operating system as well. Concurrency1/prefetch1; no swap for
owned containers; no real orders or source acquisition.

The prior source projection alone measured~142 MiB Python RSS and~2.4 MiB state,
not full-service memory. Reserve up to64 MiB new owned persistent state plus
bounded1 MiB logs per role and1 MiB command log; target additional writable disk
<=128 MiB excluding pre-existing images and explicitly bounded service tmpfs.
Measure actual free bytes first and retain at least256 MiB disk reserve. If
cached images/services are missing, no reliable additional image estimate is
possible with the daemon down: stop rather than invent a fit. These Mac
estimates do not reset, borrow from or raise LeoMax's separate original4 GiB
cumulative cap.

Allow up to120s service readiness and120s Job completion; source command timeout
remains60s. Exit immediately on failed service, wrong source/version/owner,
failed authorization, publication failure, missing/hash-mismatched attachment,
budget breach or cleanup uncertainty. Do not fix these by changing identity,
using a production endpoint, falling back to local artifacts or rebuilding.

No actual attempt was launched here. The original LeoMax identity patch and its
sealed receipts remain untouched; its coordinator owns that independent retry.
