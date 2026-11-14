# ADR 175: One React web shell with desktop Dockview and mobile Ionic tabs

Status: React shell active; the legacy IIFE frontend is retired.

Brand rule: the new shell is TradeResearch. FactorTester remains the name of the
factor-testing sub-capability and of compatibility aliases only; do not add new
user-visible FactorTester labels to React pages.

Visual rule: this is a shell/runtime migration, not a redesign. Reuse the
existing FactorTester tokens, typography, navigation density, spacing, chart
chrome and dark/light behavior. A page may move into React only after its
desktop, mobile and macOS WebView appearances match the current page.

## Decision

Use one React application and one React runtime for the web client.

- Desktop: React Router + Dockview React for the workspace, preserving the
  current FactorTester navigation and visual language.
- Mobile/PWA: React Router + Ionic React `IonTabs` for a narrow bottom
  navigation and a workspace/open-pages list.
- Charts: keep the vendored Lightweight Charts build; it renders only, while
  data, indicators and Job state stay in FactorTester APIs.
- Native later: Capacitor wraps the same web build; it does not fork pages.

Chart components live under `web/app/src/charts/workbench` and are imported by
the desktop/mobile app bundles, so chart mounting uses each app's React and
ReactDOM modules. Only the vendored Lightweight Charts renderer is fetched on
demand; there is no standalone chart-workbench bundle or second React runtime.

## Workspace rules

- A page is identified by a stable page ID and URL; layout serialization stores
  only page IDs, groups and positions, never business results.
- Dockview's `always` rendering is opt-in for pages that require retained DOM.
  Hidden chart pages pause subscriptions and drawing.
- Mobile uses the same page registry and recent/open-page list, but not the
  desktop split layout.
- Lazy-load routes; the mobile build must not include desktop-only modules.

## Client/server boundary

- Manager serves only Web/API assets needed by the selected branch and port.
- Desktop can add local data sources and connect a local Nautilus for
  backtest/paper/live.
- Mobile only calls a server; execution and data authority stay server-side.
- No duplicate page implementation or duplicate React runtime between manager,
  macOS WebView and chart workbench.

## Deployment rule

apt/pip/Docker and build caches are reused across releases. A new release
transfers only changed repository objects and the Nautilus submodule delta, and
compiles only affected artifacts. A failed release keeps the previous image.

## Migration and retirement

1. Baseline routes, tab sessions, assets, startup and chart memory.
2. Add the React Router shell and page registry.
3. Move one real page (Job result or product chart) into Dockview.
4. Add Ionic tabs and the mobile open-page list.
5. Migrate routes with desktop/mobile/macOS viewport acceptance.
6. The product no longer supports the old IIFE pages. Their source tree and page
   modules are removed; former page URLs redirect to `/app`, and the retired
   `/research-static` asset route returns 404.

Only explicitly allow-listed compatibility helpers remain under
`static/vendor/web-app/compat/` where current React pages still consume them.
These helpers are not a second page shell or a supported route surface. New Web
work belongs in `web/app`; removing a compatibility helper requires first
replacing its React consumers.

2026-11-12 implementation update: the old factor page endpoints for listing
page factors, adding a factor by parameters, and reading factor/return/price/
distribution series have no React or server consumers and now return 404. Their
Flask package was removed. Factor-library formula preview remains active under
`server/modules/custom_factors`, and the series-formatting helpers still used by
direct factor evaluation now live beside that evaluation flow.

2026-11-14 implementation update: the standalone chart-workbench package and
its duplicate React bundle were retired. Price and factor charts are mounted
from the React app module graph, while Lightweight Charts remains lazy-loaded.
The dormant asset-chart module moved into the app chart source tree; it is not
published or exposed as a global until an app page consumes it.


## ADR hygiene

When a page or boundary changes, update the ADR that owns it. Mark superseded
sections explicitly instead of leaving contradictory instructions. Do not keep
an old "independent runtime" or "legacy page is authoritative" statement after
the replacement has passed parity.
