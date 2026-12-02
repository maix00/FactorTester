# Installed source tasks: local acceptance (#443, 2026-12-03)

Architecture: [ADR 195](../adr/195-installed-source-tasks.md). Exact local
receipt/hash and limitations: [audit](../audits/443-installed-source-tasks-local-2026-12-03.json).

## Implemented path

The normal Manager and business-port authoring APIs list source-owner task
capabilities, submit idempotent Jobs, and save/disable daily mandates. The
existing service worker heartbeat publishes installed safe metadata. The normal
planner and **default** executor execute the frozen source command and retain
hashed artifacts. No fixture executor registration is required. Daily checks
are part of the existing dispatcher loop, not a separate monitor service.

The Web task page now opens the shared details panel for source tasks. It shows
bundle/node and research timezone, explicit research date, daily time, plan
status, pause and the original Job-detail link. It uses the existing data table
and Job result view. Source clocks and visitor display clocks remain separate.
Clock simulation is supported by the API only when the installation explicitly
declares its flag; the ordinary Web run action does not turn it on silently.

## Reproduce without services or source writes

Use the documented GTHT Python environment and the source-owner checkout with
its existing `.venv`. Choose a new owned state directory. Do not point this at
production Job storage or inventory.

```sh
/opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python -m tests.benchmarks.verify_installed_closeout \
  --provider-root /Users/maxdeux/.hermes/workspace/fund_scraper \
  --state .artifacts/acceptance/443-source-task-closeout-new
```

This installs only a small private fixture manifest into owned state. It pins
the accepted source code, contract, protocol and directly consumed candidate
files; the version manifest binds its other files. It independently checks all
frozen source receipt files before/after. The command's source-owned projection
is offline and bounded; it does not fetch or refresh candidates. Initial
attempts that included the full 2,190-file historical version inventory in a
64KiB installation definition were correctly rejected. The definition now pins
only consumed files and the binding manifests; no metadata budget was raised.

The accepted run used source snapshot `94074a9fb8e330bd0c46`, candidate version
`0d8760e42481dcdd`, source command commit
`104de0fd37f4c6c1561c6fb6188bc5376ccf69ca`:

- 2026-12-03: 290 current comparable rows, eight categories; 96 retain, 138 watch,
  56 exclude. The entire projected result equals the accepted source output.
- Same source revision/date returns the identical Job ID. Each of the two Jobs
  retains four artifacts; fresh readback verifies every artifact hash.
- Explicit 2026-12-10 clock simulation: zero current comparables, no old evidence
  rewrite. It is a freshness simulation, not future NAV or a predictive result.
- A source-timezone daily mandate submits/reuses the normal current Job and is
  disabled afterward. Other focused tests verify an accepted installation
  revision, an unavailable worker, and pause while offline.
- Normal Manager HTTP submission is separately tested with its positive session
  provider fixture and preserves stable owner issuer/subject in Job storage.

Browser validation uses actual Chrome because the Browser plugin is absent.
The shared panel's API responses are successful UI fixtures; its evidence table
uses the real 290 source rows when `TR_CLOSEOUT_BROWSER_INPUT` is supplied.
It verifies desktop 1280px and mobile 390px in a New York browser, save/pause/run,
normal Job-detail reference, changed evidence rows on page 2, no console/page
errors and no document overflow. Screenshots were inspected. This does not
claim a browser-to-real-queue end-to-end test.

```sh
TR_CLOSEOUT_BROWSER_INPUT="$PWD/.artifacts/acceptance/443-source-task-closeout-r4-20261203/frontend-input.json" \
  /opt/homebrew/Caskroom/miniconda/base/envs/GTHT/bin/python -m pytest -q \
  tests/scripts/test_source_tasks_browser.py
npm --prefix web/app run typecheck
```

## Remaining managed acceptance

No production inventory/mandate was written. The source owner must explicitly
install its trusted definition on a compatible, same-Manager service worker;
that worker must share the existing Job authority and publish the exact live
installation offer. The dispatcher and ordinary queues then perform delivery.
A full managed acceptance still needs normal live Keycloak authorization,
actual AMQP dispatch and central CouchDB artifact/readback with the exact
published version. LeoMax's separately sealed identity retry is owned by the
coordinator; this work neither changes it nor claims it passed. Remote
execution-node task capability support remains outside this first-party service
worker version. Do not substitute a same-named directory on another machine.

No new TrialPlan or other approval prerequisite was added to research. The
retrospective source result retains category/benchmark/unknown-fee distinctions;
it supplies no missing historical availability or mature out-of-sample labels.
Rollback disables mandates, reverts the commits, and retains the additive table
and immutable Job evidence; no source data migration is required.

Mac service availability check and exact next-stage contract (blocked before
execution): [AMQP/central readback plan](source-task-managed-mac-next.md).
