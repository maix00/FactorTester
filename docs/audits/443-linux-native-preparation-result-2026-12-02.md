# Actual Linux native reuse and fixture preparation

The current #443 native build identity recomputes to 96d4197085f5ab3892f5544258286af1c357bb8442cc598b0d562426576f20ab,
using the initialized, clean pinned vendors and committed composition/Rust tree.
The matching wheel is present in the existing local cache. This is an actual
artifact inspection, not an inference from the package's 2.0.0rc8 version.

The [machine-readable evidence](443-linux-native-cache-match-2026-12-02.json)
records exact hashes, sizes, ELF architecture, ABI tags and all 56 matching
Nautilus Python facade files. The runtime extension SHA-256 is
cb59c51a0d8a0da600b1b9148fee7351a26e3c98ec10948c596bbb5a2146cdd7.
Alpha's standalone wheel also matches its retained build receipt and current
1e88eda source pin. Old public worker revision 823a4a67c pins Alpha 78008d8 and
Nautilus fd9b4e1, with a different composition tree; it is not a current runtime.
No verified current runtime-image receipt was found in the inspected local
artifact locations. LeoMax's latest Manager tag remains unqualified, and will
not be started as a service or assumed to supply compatible native code.

The two verified wheels total 57,793,896 bytes, with 181,840,124 uncompressed
bytes. The dedicated context under
.artifacts/acceptance/443-linux-wheels-2026-12-02 uses hard links plus a normalized
relative checksum manifest, adding no second copy of those wheel bytes. No
wheel was rebuilt or repacked. The audit command is reproducible:

~~~bash
python -m tests.benchmarks.audit_execution_native
~~~

Fresh fixture preparation created nine owner-only files totaling 26,674 bytes
under .artifacts/acceptance/443-linux-fixture-2026-12-02. The containing directory
is mode 0700; configuration/secret files are mode 0600. It contains a unique
localhost realm, independent report/owner-lookup service identities, credentials,
runtime settings and a 24 KiB seed DB. The seed was read from the local source
in SQLite read-only mode and contains exactly T.CFE/TL.CFE public product rows
and empty factor-source tables. Tests prove account tables and factor source
bytes are not exported and existing destinations are not overwritten. No secret
was printed or committed. These are prepared files, not a validated Keycloak
import or live CouchDB publication.

## Concrete next operation

Use tests/benchmarks/fixtures/worker-runtime.Dockerfile, a standalone Python
3.14 execution/acceptance image. It uses the same digest-pinned Python base
already declared by the repository and checks glibc >=2.39. It installs only
reviewed local binary Python wheels and the two verified native wheels with
network disabled, then copies the selected application/test source. It does
not install a compiler, browser, Agent CLI, Manager launcher or WireGuard.
Its default entrypoint is Python. The fixed dependency subset inherits versions
from the tested repository profile; a complete Linux wheelhouse and checksums
must still be obtained from an approved source. No wheelhouse download occurred.

After authorization, freeze a clean #443 source checkout and stage only the
selected source paths plus the verified native context on LeoMax. With the
reviewed Python wheelhouse and pinned base available to a bounded builder:

~~~bash
docker buildx build --builder "$TR_ACCEPTANCE_BUILDER" --platform linux/amd64 --pull=false --network=none \
  --file tests/benchmarks/fixtures/worker-runtime.Dockerfile \
  --build-context native-wheels="$TR_NATIVE_WHEELS" \
  --build-context python-wheels="$TR_PYTHON_WHEELS" \
  --build-arg FACTORTESTER_REVISION="$TR_SOURCE_REVISION" \
  --build-arg ALPHA_VENDOR_REVISION=1e88eda062556fbb415c253bf5ecc0d863088569 \
  --build-arg NAUTILUS_VENDOR_REVISION=850675772f632ceeb7f81dd7a42f645bff72e270 \
  --tag "traderesearch-execution-acceptance:$TR_SOURCE_REVISION" --load .
~~~

Record the resulting immutable image ID and actual native binary hash, then run
the planner with --requirements-profile pointing to
tests/benchmarks/fixtures/worker-runtime-requirements.txt. The existing
[runbook](../runbooks/leomax-isolated-execution-acceptance.md) supplies the
network-free probe and subsequent single-worker/persistence acceptance commands.
No cold Rust build or multi-GiB Cargo cache allocation is required.

Measured native inputs are about 55 MiB compressed/173 MiB unpacked. Image and
wheelhouse sizes are not yet measured: use a provisional 4 GiB **additional**
build-space ceiling on LeoMax for base/dependencies/image/cache and stop for
review before exceeding it. This is a planning allowance, not allocated space
or evidence that the complete image fits. Scientific dependency downloads may
dominate; allow roughly 10–30 minutes for first acquisition/assembly and only
minutes with all inputs cached. These are estimates, not performance results.
Rust compile time for this path is zero. The isolated runtime caps remain
5808 MiB total and 2 CPUs/2 GiB for the single worker/controller; check actual
available memory and disk before activation. LeoMax's operator-verified engine
has 24 CPUs and about 15.3 GiB MemTotal. This Mac has 93 GiB free, but this review
allocated only the small fixture files and hard-link metadata here, with no
image archive, dependency download or compiler cache added.

The next step is **not only running a test**. It still needs authorized transfer
of the small native/source inputs, acquisition of missing Python-base/dependency
and dedicated fixture-service images, bounded image assembly, and then private
fixture startup/testing on LeoMax. That authorization need not include production
network routes, broker access, node registration, grants, deployment, trading or
the existing Manager/WireGuard services. Current authorization covered read-only
artifact inspection and local file/test preparation; none of those future
Docker/network actions was executed.

The local focused suite passed 91 tests, including mismatched checksum/platform,
facade and image-profile rejection, private fixture isolation, metadata filtering
and the real cross-process descriptor probe. Hooks run normally. Runtime imports
in the new Dockerfile, Linux cgroups, fixture realm import and complete T/TL
replay are still pending actual isolated execution.
