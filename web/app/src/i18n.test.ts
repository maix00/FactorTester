import assert from "node:assert/strict";
import test from "node:test";

const saved = new Map<string, string>();
(globalThis as any).localStorage = {
  getItem: (key: string) => saved.get(key) ?? null,
  setItem: (key: string, value: string) => saved.set(key, value),
};
saved.set("tr.language", "en");
(globalThis as any).document = { documentElement: { lang: "" } };

test("shared resources translate nav and jobs keys", async () => {
  const { default: i18n } = await import("./i18n.ts");
  assert.equal(i18n.t("nav.research"), "Research");
  assert.equal(i18n.t("brand.name"), "TradeResearch");
  assert.equal(i18n.t("bundleName"), "Bundle");
  assert.equal(i18n.t("dataSources.bundle"), "Bundle");
  assert.equal(i18n.t("adminFunctions.manageUsers"), "Manage users and permissions in Keycloak");
  assert.equal(i18n.t("configuration.strategyFields.signal"), "Signal factor");
  assert.equal(i18n.t("configuration.strategyFields.entry"), "Entry factor");
  assert.equal(i18n.t("configuration.strategyFields.exit"), "Exit factor");
  assert.equal(i18n.t("configuration.strategyFields.threshold_mode"), "Threshold mode");
  assert.equal(i18n.t("configuration.strategyFields.quantile_entry"), "Entry quantile");
  assert.equal(i18n.t("configuration.strategyFields.quantile_exit"), "Exit quantile");
  assert.equal(i18n.t("configuration.values.absolute"), "Absolute thresholds");
  assert.equal(i18n.t("configuration.values.cross_section_quantile"), "Cross-sectional quantile");
  assert.equal(i18n.t("configuration.strategyFields.allocation_policy"), "Target allocation");
  assert.equal(i18n.t("configuration.values.inverse_volatility"), "Inverse volatility");
  assert.equal(i18n.t("configuration.strategyFields.quantity_rounding_policy"), "Order quantity rounding");
  assert.equal(i18n.t("configuration.values.nearest_lot"), "Nearest lot");
  await i18n.changeLanguage("zh");
  assert.equal(i18n.t("nav.research"), "研究台");
  assert.equal(i18n.t("brand.name"), "TradeResearch");
  assert.equal(i18n.t("bundleName"), "数据源丛");
  assert.equal(i18n.t("dataSources.bundle"), "数据源丛");
  assert.equal(i18n.t("technicalDocs.orgDatabase"), "本地数据库与数据源丛");
  assert.equal(i18n.t("technicalDocs.bundleSource"), "数据源丛留在数据所在主机");
  assert.equal(i18n.t("technicalDocs.localBundle"), "本机数据源丛与有界缓存");
  assert.equal(i18n.t("technicalDocs.dataOnlyBundle"), "本机数据源丛 / 数据文件");
  assert.equal(i18n.t("executionTopology.createFirst").includes("Bundle"), false);
  assert.equal(i18n.t("adminFunctions.manageOrganizations"), "在 Keycloak 中管理机构");
  assert.equal(i18n.t("configuration.strategyFields.signal"), "信号因子");
  assert.equal(i18n.t("configuration.strategyFields.entry"), "入场因子");
  assert.equal(i18n.t("configuration.strategyFields.exit"), "退出因子");
  assert.equal(i18n.t("configuration.strategyFields.threshold_mode"), "阈值模式");
  assert.equal(i18n.t("configuration.strategyFields.quantile_entry"), "入场分位");
  assert.equal(i18n.t("configuration.strategyFields.quantile_exit"), "退出分位");
  assert.equal(i18n.t("configuration.values.absolute"), "绝对阈值");
  assert.equal(i18n.t("configuration.values.cross_section_quantile"), "横截面分位");
  assert.equal(i18n.t("configuration.strategyFields.allocation_policy"), "目标分配");
  assert.equal(i18n.t("configuration.values.inverse_volatility"), "逆波动率");
  assert.equal(i18n.t("configuration.strategyFields.quantity_rounding_policy"), "下单数量取整");
  assert.equal(i18n.t("configuration.values.nearest_lot"), "按手数就近取整");
  assert.equal(i18n.t("jobs.task"), "任务");
  assert.equal(i18n.t("missing.key", { defaultValue: "fallback" }), "fallback");
});
