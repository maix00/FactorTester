# TradeResearch CLI Research Jobs

The CLI is a remote HTTP client. Research execution has one lifecycle:

1. Create or select a durable research `workspace`.
2. Write the complete open-ended ResearchConfiguration into the workspace. Registry-defined shared and per-analysis settings are preserved without a field whitelist.
3. Submit an immutable `run`; each requested analysis becomes a `job` under that run.
4. Observe, cancel, retry, and query results by `job_id`.

Inside a page-bound Profile Agent runtime, inspect and atomically fill the
currently assisted page with one registered structured document:

```bash
traderesearch assist inspect
traderesearch assist drafts create --file assistance.json
traderesearch assist drafts validate <draft-id>
traderesearch assist drafts apply <draft-id>
# create also accepts --stdin; the Manager retains the resulting draft.
```

The page publishes the schema and current document. Test pages expose the same
`configuration` shape later frozen as `RunSpec.configuration`; factor and
custom-analysis pages expose their own registered draft schemas. Apply is
all-or-nothing and fails if the person edited the page after inspection.

```bash
traderesearch workspace create \
  --factor-family SgCCS \
  --factor-family MmRet \
  --factor 'SgCCS=SgCCS|P:CA|N:10d'
traderesearch workspace templates
traderesearch workspace load-template <configuration_id>
# Inspect the same configuration contract used by the Web editor.
traderesearch describe backtest --locale en
# Replace the active configuration from a complete JSON object:
traderesearch workspace update --file research-configuration.json

# Inspect policy roles, then configure one strategy atomically.
traderesearch strategy intent describe
traderesearch strategy intent show --group A1 --json
traderesearch strategy intent configure A1 \
  --role screen=LiquidityGate --screen-rule gte --screen-lower 1 \
  --role sizing=InverseRisk --allocation-policy factor_sizing \
  --sizing-transform inverse --json

# Public strategy entry: templates and custom Strategy Actor specs.
# StrategyPlan is produced internally after validation; it is not a user-written template.
traderesearch strategy list --json
traderesearch strategy template show cross_sectional_group --json
traderesearch strategy validate --spec strategy.yaml --json

# 持久策略库：策略带不可变源码版本，可按权限共享。
traderesearch strategy-library list --scope mine --json
traderesearch strategy-library show strategy:<owner>/<name> --json
traderesearch strategy-library revisions list strategy:<owner>/<name> --json
traderesearch strategy-library revisions show strategy:<owner>/<name> <revision-ref> --json

# 当前测试配置中的临时策略：只随 ResearchConfiguration 保存，绝不写入策略库。
traderesearch workspace strategy list
traderesearch workspace strategy add-inline \
  --name "盘中反转" --source-file strategy.py \
  --entrypoint IntradayReversal --target-strategy-id group-1
traderesearch workspace strategy update-inline <binding-id> \
  --source-file strategy-v2.py
traderesearch workspace strategy bind-library \
  --strategy-ref strategy:<owner>/<name> \
  --revision-ref <revision-ref> --target-strategy-id group-2
traderesearch workspace strategy show <binding-id> --json
traderesearch workspace strategy unbind <binding-id>

# Validate the full panel through GTHT and freeze its id/hashes in this workspace:
traderesearch external-factor validate \
  /path/to/gtht_handoff.json \
  --attach

traderesearch run submit \
  --analysis ic \
  --analysis factor_evaluation \
  --analysis factor_type_analysis \
  --analysis backtest

traderesearch job list
traderesearch job watch <job_id>
traderesearch job orders <job_id>
traderesearch job order <job_id> <client_order_id>
traderesearch job account <job_id> --account CFFEX-001 --currency CNY
traderesearch job status <job_id>
traderesearch job config <job_id>
traderesearch job progress <job_id>
traderesearch job output-capabilities --json
traderesearch job artifacts <job_id> --json
traderesearch job artifact <job_id> <name>
traderesearch job query-artifact <job_id> <name> --file query.json
traderesearch job download-all <job_id>
traderesearch job generate <ic_job_id> --output ic_statistics
traderesearch job cancel <job_id>
traderesearch job retry <job_id>
```

For IC jobs, forward horizons and diagnostic fields are configurable in the
active workspace.  Horizons default to the scale-aware grid; the metric
projection defaults to all fields.  To retain only selected diagnostic groups
or fields in subsequent results, use for example:

```bash
traderesearch workspace ic-horizons --sampling scale_aware
traderesearch workspace ic-metrics \
  --metric core --metric holding_half_life --exclude persistence
```

The normalized `ic_metric_selection` is stored in the result and report
artifacts.  Selecting a holding-period half-life implicitly retains
`mean_ic`, its fit dependency, and records that dependency in the metadata.
Use `traderesearch workspace ic-metrics --all` to restore the complete default.

Saved templates use the same open ResearchConfiguration schema as a workspace. Loading one updates the active configuration and restores the Web registry snapshot; a submitted RunSpec freezes the selected configuration revision and provenance.

`screen` is evaluated at every signal timestamp and changes the eligible
universe before ranking. `sizing` changes only weights inside the selected set.
The command rejects incompatible roles and role bindings that would otherwise
be ignored. A role alias may be deferred when it comes from a Profile
factor-worktree; `run preview` or `run submit` must then include
`--profile-factor-worktree` so the server can validate and freeze its private
source hash for that Run. The deferred alias is never added to the shared
factor library. Use `--clear-role ROLE` to return a role to the primary-factor
fallback.

CLI jobs use the `durable` lifecycle and do not depend on `page_uuid` or a browser view lease. Web observer-bound jobs may be cancelled after their view lease expires; refresh can reclaim the same view UUID during its grace period.

`job orders` lists Nautilus orders and can filter by strategy. `job order`
shows the matching order, fills and events from the ledgers retained for the
Job. Both support `--json`, `--limit` and `--offset` for native ledger pages.
Select `backtest_orders`, `backtest_fills` and `backtest_order_events`
individually when submitting a new backtest. For historical Jobs with a
retained `order_audit`, pass the OrderGroup ID to `job order` and optionally
use `--order-id` to narrow to one historical order.

`job account` reads the native balances from the `backtest_account` output.
Use `--account` and `--currency` to filter, then `--limit` and `--offset` to page
through their events. Balance fields in `--json` keep the ledger's decimal
strings. The historical margin-budget authoring command has been removed.

Every comparison must keep the ranking universe/product mask, signal visibility, forward-return window, next-open execution, fees, capacity, and sample slices aligned. Failed jobs retain their traceback, cancelled jobs retain a reason, and terminal records remain queryable until the configured TTL.

## Declare and retrieve Job outputs

The server is the authority for output names, Chinese descriptions, supported
formats, and source prerequisites. CLI and UI use the same HTTP contract:

```bash
traderesearch job output-capabilities --json
traderesearch run preview --analysis backtest \
  --output backtest_report --output backtest_orders --output backtest_fills
traderesearch run submit --analysis backtest \
  --output backtest_report --output backtest_orders --output backtest_fills
```

Output selections are frozen into the RunSpec. For new backtests, select each
required report or ledger before running. For test types that register
after-run outputs, such as IC, `job generate` checks each output's retained
inputs and reports missing prerequisites.

`job query-artifact` reads a bounded JSON projection through the Manager.
For a series, use `{"mode":"series","max_points":2000}` and optional inclusive
`from` and `to` bounds in Unix milliseconds. The response includes the Job,
artifact and storage identities and a sampling receipt. Query disjoint
windows and check the receipt before using projections for an exact comparison.

`job artifacts` shows server metadata, `job artifact` downloads one file, and
`job download-all` downloads a ZIP to the current workspace's local Job
directory by default. `job clear-results` deletes server-side files; local
downloads are separate and can be removed by the user or a local workspace
cleanup command.

## Confirm data availability before sample design

The Planning Agent first confirms the product range with the user. It then
requests only that scope; availability must never widen it through an implicit
provider fallback.

```bash
traderesearch product-library availability \
  --product A.DCE \
  --source Local \
  --frequency MIN1 \
  --json
```

The default command performs a low-cost static inspection. `--probe` explicitly
authorizes a registered connector to perform a network or stream probe. A
provider being installed, reachable, or entitled does not by itself prove
real-time latency or a valid signal-to-execution schedule. `--frequency` is
the actual backing data frequency: a DAY1 signal normally checks MIN1, because
native maps the trading day to its final MIN1 event before scheduling the next
tradable action.

For a user-installed connector, open the client's Web data-source settings,
install the connector manifest, and select the registered template. The device
calls the connector through the local protocol and keeps its access credentials
on that device. The manifest describes market-data members and supported account
operations. Product discovery and successful account connection alone do not
establish market-data entitlements. Use the connector's quote check before
reporting availability.

The [Tiger reference connector](../../../connectors/tiger/README.md) documents
its own setup and observed capabilities.

Before using a sample as sealed confirmation data, screen liquidity separately
from factor or backtest results. The cutoff prevents the screen from silently
inspecting later data:

```bash
traderesearch product-library liquidity \
  --product A.DCE \
  --product RB.SHF \
  --source LocalCNFuturesDAY1 \
  --as-of 2024-12-31 \
  --window-days 365 \
  --json
```

The server projects only the physical DAY1 date and VOLUME columns in one
batch scan, performs no database reads, and returns a hash-bound evidence
document. Each product reports the latest observed daily volume at or before
the cutoff, average daily volume, observed zero-volume days, and exact window
coverage. Missing calendar days are not invented as zero-volume days. Missing
files, columns, or unreadable scans are reported as `capability_gap`; the
command never substitutes turnover, open interest, MIN1 data, or a different
provider. This command records bounded liquidity evidence; it does not enforce
a trading threshold. Threshold decisions belong in the relevant analysis
configuration or report text, and are not implied by this screen.

Sample use is an optional Run-level contract rather than a separate TrialPlan.
Open validation declares intended use without claiming one-time protection:

```json
{"schema_version":1,"purpose":"validation","protection":"open"}
```

Submit it with `traderesearch run submit --sample-use-file sample-use.json`.
For a sealed comparison, use `protection: "sealed"`, a stable `comparison_id`,
and the complete, frozen set of candidate RunSpec SHA-256 hashes in
`member_run_spec_hashes`; submit the same contract for each member. Every
member can be exposed once. An omitted contract or any earlier overlapping
exposure blocks a new sealed comparison. Adding a candidate later is a new
exposure and invalidates reuse of the original sealed comparison. The server
checks the exact frozen product set and date overlap atomically for each owner.
