# React migration verification

Manager serves the interactive workspace at `/app`. React selects the page
inside that shell. Its entry captures supported launch parameters in browser
history and restores the visible URL to `/app`. The old shell and static
asset prefixes return 404. The Manager's standalone authentication pages
and the sandbox for viewing Job HTML reports have separate entry points.

| Surface | React implementation | Verification |
| --- | --- | --- |
| Research and reports | `pages/research.tsx`, `pages/research-detail.tsx`, `components/report-branch-reader.tsx` | Verify report read, edits, attachment opening and access using the report operation API. |
| Tests, historical Jobs and replay | `pages/test-bench.tsx`, `pages/test-configuration.tsx`, `components/job-detail.tsx` | Verify submission, Job restore, artifacts and result projections. Check historical Jobs via the Job API. |
| Products, factors and strategies | `pages/catalog.tsx`, `pages/product-detail.tsx`, `pages/source-detail.tsx` | Verify navigation, editor entry, and product and source selection across nodes. |
| Settings and account | `components/settings-overlay.tsx`, `pages/mobile-settings.tsx`, `pages/account.tsx` | Verify device-specific sections and restored workspace tabs on desktop and mobile. |
| Trading and documentation | `pages/trading.tsx`, `pages/technical-docs.tsx` | Verify paper and live account capabilities independently, and open a document through the workspace. |

Manager's redirect handling is in `server/manager/http/core_get_routes.py`.
Old catalog links with supported object references can launch a React detail
or editor. General old shell URLs redirect to `/app`, including retired
backtest and test-template URLs. Browser workspaces open tests and Jobs
through their React page IDs and object references.

When a historical backtest retained `equity_curve_data`, its Results tab
shows equity, drawdown, and maximum drawdown to date. The chart reads the saved
series through the authorized artifact projection. Start and end dates use UTC,
and the projection samples the selected metric so its peaks and troughs remain
visible. The chart reports the displayed point count when the range is sampled. When
saved return curves or detail JSON are present, Results also exposes the
returns chart and paginated tables. The details dropdown lists only known
retained datasets and requests one page at a time.

Use `tests/server/test_asset_bundles.py` for shell URLs, retired assets and
canonical redirects. Use `tests/scripts/test_react_surface_no_legacy_browser.py`
to check restored tabs and settings without legacy frames. Check feature and
data coverage separately from shell retirement.
