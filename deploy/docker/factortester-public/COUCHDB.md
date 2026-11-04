# Public CouchDB resource limits

The existing public CouchDB inherits a file descriptor limit of
1,073,741,816 and held about 2.1 GiB of RSS shortly after boot.
[CouchDB documents startup preallocation with large descriptor limits](https://docs.couchdb.org/en/3.5.1/install/troubleshooting.html#lots-of-memory-being-used-on-startup).

Four isolated empty-database runs on Docker Linux arm64 used the same
cached image, one CPU and 512 MiB with no swap. Lowering nofile from
1,048,576 to 65,536 reduced median BEAM RSS from 104.2 to 89.2 MiB.
Both runs at each setting completed document create, read and delete.
The local kernel cannot reproduce the public instance's original limit.
Measure public memory after rollout.

1. Confirm rollout authorization, quiesce affected writes, verify active
   Jobs and take a consistent backup. Record report and branch refs,
   deletion states and sync heads for readback.
2. Set TR_PUBLIC_COUCHDB_IMAGE to the reviewed, already present image ID
   and load COUCHDB_USER and COUCHDB_PASSWORD into the invoking process
   from the current protected server configuration. Run
   `docker compose -p traderesearch-public-couchdb -f compose.couchdb.yaml config --quiet`.
   Compare both mounts and the private network with the live container.
3. Stop the existing CouchDB and rename it factortester-couchdb-rollback.
   Retain its configuration and image. Start the replacement using the
   same Compose project with `up -d --wait`. Ensure only one container
   opens the data directory at any time.
4. Check _up, nofile, cgroup limits, memory and representative Manager
   readback against the preflight refs. On failure, stop and remove the
   replacement, restore the original container name and start it.
   Retain the rollback container through acceptance.
