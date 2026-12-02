# Public recovery and worker startup ordering

The user authorized one normal ECS reboot on 2026-12-02. The request used
ForceStop=false. The instance remained Stopping for about nine minutes before
returning to Running; SSH and verified HTTPS then recovered. Exact observations,
request identity, resource samples and version hashes are retained in the
[bounded review record](443-public-reboot-review-2026-12-02.json).

The Manager application, health endpoint and Keycloak discovery returned 200.
CouchDB was healthy at approximately 115 MiB of its 1 GiB limit, with nofile
65536. The host had 5456 MiB available and zero swap use at the later sample.
These are post-start samples, not sustained workload or peak-memory acceptance.

## Observed worker failure

At 02:52:46.485 UTC, Celery could not import its application: node_worker_app
imported worker_app, which synchronously registered its target heartbeat and
requested a Keycloak client-credentials token. That HTTP request failed with
ConnectionRefusedError 111 wrapped by URLError. Keycloak reported startup
complete at 02:52:47.547 UTC. The worker restarted once and reported Celery
ready at 02:52:55.909 UTC. The exception stack identifies the identity request;
RabbitMQ's concurrent startup alone does not explain that stack.

The running worker uses solo, concurrency one and prefetch one. Its worker_app
file hash exactly matches the file in its image revision, current feat and main.
It still starts the heartbeat during module import. The Manager and worker
image revisions differ; the file-content comparison establishes that this
specific lifecycle fix is absent, rather than relying on revision inequality.

#443 already moves heartbeat startup to worker_ready and performs registration
in a retrying background thread, alongside its single-child prefork migration
(8e03d7934 and 276e23466). The new regression reproduces an initial identity
connection refusal, verifies the next timed iteration succeeds, and checks that
the ready callback performs no identity I/O or duplicate thread startup. The
focused suite passed 128 tests; the normal commit hook passed 14. No Rust or
wheel rebuild was needed. No fix was deployed during this review.

## Limits and next execution boundary

The startup race is supported by the stack and readiness timestamps. It does
not establish the cause of the preceding unresponsive host or prolonged
shutdown. The previous-boot kernel journal was unavailable. TLS unknown-CA
messages coincided with the initial client trust probe and do not prove an
application failure; subsequent process-local verification used the certificate
obtained over the existing authenticated SSH channel.

Production remains running. No further restart, configuration change, node
registration or production workload was initiated. The recovered production
Docker daemon must not be repurposed as the isolated Linux acceptance fixture.
The dedicated-runner prerequisites in the
[slice review](443-slices-2-3-boundaries-2026-12-02.md) still apply. Local #443
regression and historical export analysis can proceed independently.
