import React, { useEffect, useMemo, useState } from "react";
import { Alert, Button, Card, Spin, Tabs } from "antd";
import { ExportOutlined, ReloadOutlined, SafetyCertificateOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import { useAuth } from "../auth.tsx";
import { DeviceSettings } from "../components/device-settings.tsx";
import { AdminFederationSettings } from "../components/admin-federation-settings.tsx";
import { FunctionPage } from "../components/function-page.tsx";
import { SettingsSection } from "../components/settings-section.tsx";
import { request } from "../configuration/api.ts";

type Directory = {
  identity_provider?: string;
  managed_externally?: boolean;
  message?: string;
  admin_scope?: "realm" | "organization_or_level";
  admin_console_url?: string;
};

type IdentityArea = "organizations" | "users";

function safeAdminURL(value: unknown): string {
  if (typeof value !== "string" || !value.trim()) return "";
  try {
    const url = new URL(value, window.location.href);
    const sameOrigin = url.origin === window.location.origin;
    const realmConsole = /^\/identity\/admin\/[A-Za-z0-9._-]+\/console\/?$/.test(url.pathname);
    return sameOrigin && realmConsole && !url.search && !url.hash ? url.href : "";
  } catch {
    return "";
  }
}

export function AdminFunctionsPage(): React.ReactElement {
  const { t } = useTranslation();
  const { session } = useAuth();
  const [tab, setTab] = useState("organizations");
  const [directory, setDirectory] = useState<Directory | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const isSuperAdmin = session?.admin_capabilities?.includes("admin_console:manage") === true;
  const isFederationAdmin = session?.admin_capabilities?.includes("federation:manage") === true;
  const isIdentityAdmin = session?.admin_capabilities?.includes("identity:manage") === true;
  const isOrganizationAdmin = session?.role === "org_admin";
  const isAdmin = isSuperAdmin || isIdentityAdmin || isFederationAdmin;

  const visibleTabs = useMemo(() => isSuperAdmin ? [
    "organizations", "users", "devices", "mihomo", "federation", "controlDatabase", "manager",
  ] : isIdentityAdmin ? [
    ...(isOrganizationAdmin ? ["organizations"] : []), "users", "devices",
    ...(isOrganizationAdmin && isFederationAdmin ? ["federation"] : []),
  ] : [], [isFederationAdmin, isIdentityAdmin, isOrganizationAdmin, isSuperAdmin]);

  const activeTab = visibleTabs.includes(tab) ? tab : visibleTabs[0];
  const identityTab = activeTab === "organizations" || activeTab === "users";

  useEffect(() => {
    if (!identityTab) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    void request("/api/admin/account-directory", { signal: controller.signal })
      .then((value) => { if (!controller.signal.aborted) setDirectory(value as Directory); })
      .catch((reason) => { if (!controller.signal.aborted) setError(reason.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [identityTab, revision, session?.username]);

  const adminURL = useMemo(() => safeAdminURL(directory?.admin_console_url), [directory?.admin_console_url]);

  if (!isAdmin) {
    return <FunctionPage className="tr-workspace-surface" title={t("adminFunctions.title")}>
      <Alert type="error" showIcon message={t("adminFunctions.permissionRequired")} />
    </FunctionPage>;
  }

  const identityContent = (area: IdentityArea): React.ReactNode => {
    if (loading || (!directory && !error)) return <div className="tr-admin-federation-loading"><Spin aria-label={t("loading")} /></div>;
    if (error) return <Alert type="error" showIcon message={t("adminFunctions.loadFailed")} description={error}
      action={<Button icon={<ReloadOutlined />} onClick={() => setRevision(value => value + 1)}>{t("retry")}</Button>} />;
    if (directory?.identity_provider !== "keycloak") return <Alert type="warning" showIcon
      message={t("adminFunctions.keycloakUnavailable")}
      description={directory?.message || t("adminFunctions.keycloakUnavailableHint")} />;
    const isOrganizations = area === "organizations";
    return <div className="tr-admin-identity">
      {!isSuperAdmin ? <Alert className="tr-admin-scope-notice" type="warning" showIcon
        message={t("adminFunctions.scopedKeycloakNotice")}
        description={t("adminFunctions.keycloakScopedAdministrationHint")} /> : null}
      <Card className="tr-admin-provider" bordered>
        <div className="tr-admin-provider-mark"><SafetyCertificateOutlined aria-hidden="true" /></div>
        <div className="tr-admin-provider-copy">
          <div className="tr-admin-provider-title">
            <h2>{t(isOrganizations ? "adminFunctions.organizations" : "adminFunctions.users")}</h2>
          </div>
          <p>{t(isOrganizations ? "adminFunctions.organizationDescription" : "adminFunctions.userDescription")}</p>
        </div>
        <Button type="primary" icon={<ExportOutlined />} href={adminURL || undefined}
          target="_blank" rel="noopener noreferrer" disabled={!adminURL}>
          {t(!isSuperAdmin ? session?.role === "level_admin"
            ? "adminFunctions.manageHierarchyMembers"
            : "adminFunctions.manageOrganizationMembers"
            : isOrganizations ? "adminFunctions.manageOrganizations" : "adminFunctions.manageUsers")}
        </Button>
      </Card>
    </div>;
  };

  const allTabs = [
    { key: "organizations", label: t("adminFunctions.organizations"), children: activeTab === "organizations" ? identityContent("organizations") : null },
    { key: "users", label: t("adminFunctions.users"), children: activeTab === "users" ? identityContent("users") : null },
    { key: "devices", label: t("adminFunctions.devices"), children: activeTab === "devices" ? <DeviceSettings scope="admin" /> : null },
    { key: "mihomo", label: "Mihomo", children: activeTab === "mihomo" ? <SettingsSection section="mihomo" adminSurface /> : null },
    { key: "federation", label: t("adminFunctions.federation"), children: activeTab === "federation" ? <AdminFederationSettings /> : null },
    { key: "controlDatabase", label: t("adminFunctions.controlDatabase"), children: activeTab === "controlDatabase" ? <SettingsSection section="controlDatabase" adminSurface /> : null },
    { key: "manager", label: t("adminFunctions.runtime"), children: activeTab === "manager" ? <SettingsSection section="manager" adminSurface /> : null },
  ];
  const tabItems = allTabs.filter(item => visibleTabs.includes(item.key));

  return <FunctionPage className="tr-workspace-surface" title={t("adminFunctions.title")}>
    <div className="tr-admin-tab">
      <Tabs aria-label={t("adminFunctions.title")} activeKey={activeTab} onChange={setTab} items={tabItems} />
    </div>
  </FunctionPage>;
}
