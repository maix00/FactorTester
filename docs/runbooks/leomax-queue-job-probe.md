# LeoMax isolated AMQP Job probe

Requires the successful queue image receipt with SHA-256
`addfa899cf5d4efd9371bee25aa41076cffcfa9ebeed6cfd7d182fa1a4c5129d`.
Uses the already admitted immutable runtime and RabbitMQ images only. Keycloak
and CouchDB are not started. No production registration, ports, network creation,
image pulls/builds, private data or market files. No native wheel is transferred.

Generate the small reviewed package on the #443 source tree:

```
python tests/benchmarks/package_leomax_queue_job.py --output <fresh-directory>
```

Transfer only its tar, verify the printed archive SHA-256 and extract it into a
new folder under the original Windows Acceptance directory. Do not change the
sealed phase1 package. Run Windows Python with absolute paths:

```
python <new-folder>\run_leomax_queue_job.py --bundle-root C:\Users\22805\Acceptance\tr443-phase1-43acf16a --image-admission <successful-admission-result.json> --expected-manifest-sha256 <printed-manifest-sha256>
```

Admission preserves the original Docker-free baseline (1,020,757,929,984 bytes),
original local charge (540,163,880), cumulative additional 4 GiB cap and 256 MiB
reserve. It measures actual current Docker df plus the entire original local
Acceptance tree, including old inputs/receipts and this new package. It carries
forward the historical image-admission peak and admits a prospective 64 MiB.
Windows free space and a 16 MiB probe-output cap are also enforced. It refuses
insufficient headroom rather than rebasing or deleting prior evidence.

RabbitMQ runs with network=none, 512 MiB/no swap, 0.5 CPU, bounded RAM filesystems
for database/log/temp. The runtime shares only that container's loopback network
namespace, with 1 GiB/no swap, 1.4 CPU and 64 MiB /tmp. Monitor uses 32 MiB/0.1 CPU;
aggregate CPU is 2 and container memory limits total 1,568 MiB, below 5,808 MiB.
Both root filesystems are readonly. No service is exposed on host ports. The
runtime gets reviewed Python source through a readonly /data-io mount and its
own small persistent result directory through /shared-cache. Source overlay
hashes and the original native extension SHA are checked; no native override.

The probe authenticates to a disposable AMQP broker and requires rejection of
an incorrect password. It publishes a planning task, uses the actual outbox for
execution, starts the normal Celery worker with one prefork child, computes a
three-product synthetic rank using Alpha Rust, reopens the terminal Job and JSON
series/receipt, and checks duplicate broker redelivery does not rerun it. Worker
PID must differ from controller. It records actual cgroup peak/max/swap. All
containers it owns are cleaned; state, logs, original failures and receipts remain.

This is **not** Keycloak-authenticated submission, CouchDB acceptance, fund data
research, full T/TL replay or any trading. Synthetic owner issuer/subject is local
fixture evidence only. Formal HTTP submission already uses existing /api/runs;
it is separately covered by the verified-principal HTTP fixture. Real Keycloak
and central CouchDB persistence remain later isolated stages; do not infer them
from RabbitMQ guest authentication or pull another image without budget admission.

Publisher reliability follow-up: the revised source package also includes
`server/jobs/dispatch/dispatcher.py`, enabling blocking broker confirmations,
mandatory persistent messages and bounded socket/confirmation waits. The probe
records planning/outbox confirmation durations and then stops the worker before
reopening the terminal Job and artifact hashes from a fresh Python process.
A non-graceful worker shutdown fails the probe rather than certifying persistence.
This remains local filesystem/SQLite evidence, not a central CouchDB or broker
restart-durability claim. Preserve the earlier package and receipts; use a new
extracted directory and its new independently supplied manifest hash. Do not run
two copies concurrently or rebuild/re-pull images for this correction.

Resource admission now creates each service container without starting it,
inspects its effective Docker limits, then starts it only when memory/swap,
aggregate CPU allocation, PID limit, readonly root, unprivileged mode and the
exact none/shared-loopback namespace match. Any host-port binding is rejected
before service startup. A rejected owned container is still cleaned, and the
failed receipt is retained. This does not change the original resource budget.
