export type PageScope = "desktop" | "mobile" | "both";

export interface PageDefinition {
  id: string;
  title: string;
  scope: PageScope;
  mobileTab?: string;
  icon?: string;
  sidebarVisible?: boolean;
  requiredAdminCapability?: string | readonly string[];
}

const pages = new Map<string, PageDefinition>();

export function registerPage(definition: PageDefinition): void {
  if (!definition.id || !definition.title) {
    throw new Error("page id and title are required");
  }
  if (pages.has(definition.id)) {
    throw new Error(`duplicate page id: ${definition.id}`);
  }
  pages.set(definition.id, { ...definition });
}

export function getPage(id: string): PageDefinition | undefined {
  return pages.get(id);
}

export function pagesForScope(scope: "desktop" | "mobile"): PageDefinition[] {
  return [...pages.values()].filter(
    (page) => page.scope === scope || page.scope === "both",
  );
}

export function pagesForAdminCapabilities(
  scope: "desktop" | "mobile",
  capabilities: readonly string[] = [],
): PageDefinition[] {
  return pagesForScope(scope).filter(
    (page) => !page.requiredAdminCapability || (
      typeof page.requiredAdminCapability === "string"
        ? capabilities.includes(page.requiredAdminCapability)
        : page.requiredAdminCapability.some((value) => capabilities.includes(value))
    ),
  );
}

export const BUILTIN_PAGES: PageDefinition[] = [
  { id: "research", title: "研究台", scope: "both", mobileTab: "research", icon: "research" },
  { id: "test-bench", title: "测试台", scope: "both", mobileTab: "tests", icon: "runs" },
  { id: "configuration", title: "测试", scope: "both", icon: "settings", sidebarVisible: false },
  { id: "jobs", title: "任务队列", scope: "both", icon: "runs", sidebarVisible: false },
  { id: "trading", title: "交易台", scope: "both", mobileTab: "trading", icon: "trading" },
  { id: "products", title: "产品库", scope: "both", icon: "catalog" },
  { id: "factors", title: "因子库", scope: "both", icon: "factor" },
  { id: "strategies", title: "策略库", scope: "both", icon: "strategy" },
  { id: "admin", title: "管理员功能", scope: "both", icon: "account", requiredAdminCapability: ["admin_console:manage", "identity:manage", "federation:manage"] },
  { id: "technical-docs", title: "技术文档", scope: "both", icon: "docs" },
  { id: "more", title: "更多功能", scope: "mobile", mobileTab: "more", icon: "workspace", sidebarVisible: false },
  { id: "settings", title: "设置", scope: "both", icon: "settings", sidebarVisible: false },
  { id: "source-detail", title: "数据源族", scope: "both", icon: "catalog", sidebarVisible: false },
  { id: "product-detail", title: "产品详情", scope: "both", icon: "catalog", sidebarVisible: false },
  { id: "research-report", title: "研究报告", scope: "both", icon: "docs", sidebarVisible: false },
  { id: "research-detail", title: "研究", scope: "both", icon: "research", sidebarVisible: false },
  { id: "job-detail", title: "任务详情", scope: "both", icon: "runs", sidebarVisible: false },
];
