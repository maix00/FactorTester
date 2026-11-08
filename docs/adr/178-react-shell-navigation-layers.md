# ADR 178: React shell navigation and overlay layers

Status: accepted.

## Desktop

- The left sidebar contains only feature entry points (`研究`, `运行`, `交易`,
  `目录`, `账户`). It does not keep a second "opened pages" list.
- Opened pages live only in Dockview tabs/groups/splits.
- The active tab shows icon + title + close. Inactive tabs show icon only;
  their full title is available on hover.
- Tab identity is Dockview state, not the outer URL. The outer URL remains
  `/app` while tabs, splits and layout change.
- Settings is a centered global Overlay outside Dockview, with the same
  two-column layout as the legacy settings page (section nav + content).
- Notifications are a sibling global layer outside Dockview, with their own
  queue/dedupe rules.

## Mobile

- Bottom tabs are the primary navigation (`研究`, `运行`, `交易`, `工作区`,
  `设置`).
- A settings tab is a list of sections. Selecting a section opens a detail page
  with a back button; returning restores the settings list and bottom tabs.
- Workspace is a list of open/recent pages on narrow screens.
- React pages embedded in another React surface omit duplicate page chrome;
  stack-style pages provide their own header through the shared presentation
  contract.

## Layering

```text
global notifications
global settings overlay
Dockview workspace
└── per-tab isolation layer (page dialogs/drawers)
```

No page creates its own global notification host.

The generic page iframe fallback and legacy IIFE page modules have been removed.
Former page URLs redirect to the React shell, while retired legacy static assets
are unavailable. Restored `settings` and `account` desktop panes open the global
settings overlay and are removed from Dockview; standalone account rendering
reuses FunctionPage and PropertyGroups. Mobile keeps its settings list/detail
navigation; unknown or retired page IDs show a localized notice. Job HTML report
sandbox frames remain independent. React's assistant still uses an explicitly
allow-listed compatibility adapter; that helper is not a legacy page surface.

Ordinary settings share SettingsFields/PropertyGroups with compact control rows and the existing small Ant controls; they do not enlarge every row to fit default-size buttons. Account permissions are read-only projections of the current verified session roles/capabilities; the compatibility `manager` boolean is not displayed as service availability. Per-object access remains scoped to each object. Browser settings label the release section “Client” and preserve the existing signed macOS download channel and unavailable-platform states; only a desktop host with its actual native bridges uses the update label. Native-only Manager/orientation controls remain capability-based, independent of viewport width.

Web installer downloads use the selected Manager’s immutable Beta asset route only after the manifest SHA-256 matches the URL hash. An advertised localhost/public-host alias does not switch browser origins or copy a session to another Manager. Signed channel metadata remains unchanged.
