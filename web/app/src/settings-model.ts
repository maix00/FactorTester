import { hasDesktopClientBridge } from "./desktop-client.ts";
import { hasDataSourceBridge } from "./data-source-bridge.ts";
export const SETTINGS_SECTIONS = [
  { id: "account", icon: "account" },
  { id: "server", icon: "catalog" },
  { id: "dataSources", icon: "catalog" },
  { id: "controlDatabase", icon: "runs" },
  { id: "devices", icon: "trading" },
  { id: "quota", icon: "research" },
  { id: "workspace", icon: "workspace" },
  { id: "appearance", icon: "settings" },
  { id: "language", icon: "research" },
  { id: "updates", icon: "runs" },
  { id: "manager", icon: "runs" },
  { id: "profiles", icon: "account" },
  { id: "mihomo", icon: "runs" },
] as const;

export type SettingsSectionID=typeof SETTINGS_SECTIONS[number]["id"];
export const ADMIN_SETTINGS_SECTIONS = ["controlDatabase", "manager", "mihomo"] as const satisfies readonly SettingsSectionID[];

export function visibleSettingsSections(access: {
  manager: boolean;
  superAdmin: boolean;
}, host: unknown = typeof window === "undefined" ? undefined : window) {
  void access;
  return SETTINGS_SECTIONS.filter(item => !ADMIN_SETTINGS_SECTIONS.includes(item.id as typeof ADMIN_SETTINGS_SECTIONS[number]) &&
    (item.id!=="dataSources" || hasDataSourceBridge(host)));
}

/** Presentation only; package access is still authorized by the Manager. */
export function settingsSectionLabelKey(section: SettingsSectionID, host: unknown): string {
  if(section==="dataSources")return "dataSources.title";
  return section === "updates" && !hasDesktopClientBridge(host)
    ? "clientDownloads.title" : `settingsPanel.sections.${section}`;
}
