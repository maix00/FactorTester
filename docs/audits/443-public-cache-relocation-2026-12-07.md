# #443 approved public build-cache relocation — 2026-12-07

The user explicitly approved relocation of the older dedicated Python dependency
cache from `/opt/factortester-container/python-deps-cache` to
`/data/traderesearch-public-build/python-deps-cache`, followed by removal of the
verified root duplicate and the existing successful-release rotation policy.

The exclusive publish lock, exact path/type/ownership guards, frozen file-set and
full content hashes were checked before the copy and again before removal.
32,833 files (1,292,058,892 content bytes) were preserved. The frozen inventory
SHA-256 is `c852e9e9c5727f96196da6bff64ac71da8984b62ec62b83d59abc9577539ec24`.
Root free space after migration was 17,113,255,936 bytes; data free space was
21,241,741,312 bytes. The 15 GiB root admission plus 512 MiB staging allowance is
satisfied at this checkpoint. Publication must explicitly use the supported
`TR_PUBLIC_PYTHON_CACHE_ROOT` override and remeasure capacity after staging.
No service, database, application/rollback image, credential or permission changed.

The subsequent normal feat push gate rejected the push: 6,552 tests passed,
15 failed and 11 skipped. Fourteen failures came from ignored bytecode-only retired
namespaces in the older shared checkout. Strict source/ownership/file-type checks
allowed moving those caches outside the repository, preserving all 10,541,549 bytes
without changing tracked code. The remaining browser assertion checked an AntD
confirmation portal synchronously; the test now waits for the same visible text
before exercising the unchanged confirmation and authorization assertions.
The focused browser run passed both tests. No hook or permission check was bypassed.

Raw migration, quarantine and focused-test receipts are hash-indexed in the adjacent
JSON. This records storage preparation and test remediation, not a successful push,
application deployment or authenticated business acceptance.
