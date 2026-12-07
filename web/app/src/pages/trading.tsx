import React, { useEffect, useState } from "react";
import { Alert, Button, Collapse, Space, Spin, Tabs, Tag } from "antd";
import { ReloadOutlined, PlayCircleOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import { FunctionPage } from "../components/function-page.tsx";
import { ResultView } from "../components/result-view.tsx";
import { PropertyGroups } from "../components/property-groups.tsx";
import { hasDataSourceBridge } from "../data-source-bridge.ts";
import { request } from "../configuration/api.ts";
import { tradingSnapshot, type TradingMode } from "../trading-model.ts";
import { usePageInstance } from "../page-instance.ts";
import { LocalNodeAccess } from "../components/local-node-access.tsx";
import { hasDesktopClientBridge } from "../desktop-client.ts";
import {ClientBrokerAccounts} from "../components/client-broker-accounts.tsx";
export function TradingPage(): React.ReactElement {
  const { t } = useTranslation(), instance = usePageInstance();
  const [mode, setMode] = useState<TradingMode>("paper"), [revision, setRevision] = useState(0);
  const [capabilities, setCapabilities] = useState<Record<string, any> | null>(null), [error, setError] = useState(""), [loading, setLoading] = useState(false);
  useEffect(() => { if (instance.active === false) return; const controller = new AbortController(); setLoading(true); setError("");
    request("/api/nautilus/capabilities", { signal: controller.signal }).then((data) => { if (!controller.signal.aborted) setCapabilities(data); }).catch((reason) => { if (!controller.signal.aborted) setError(reason.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [revision, instance.active]);
  const snapshot = tradingSnapshot(error ? null : capabilities, mode);
  const bridgeAvailable = hasDataSourceBridge(window);
  const managerStatus = snapshot.available ? "readOnly" : snapshot.reported ? "unavailable" : "unreported";
  const localClient = hasDesktopClientBridge(window);
  const refresh = <Button icon={<ReloadOutlined aria-hidden="true" />} loading={loading} aria-label={t("configuration.reload")}
    onClick={() => setRevision(value => value + 1)}>{instance.mobile ? null : t("configuration.reload")}</Button>;
  return <FunctionPage className="tr-workspace-surface tr-trading-workbench" title={t("nav.trading")}
    actions={instance.mobile && !localClient ? undefined : <Space>{localClient ? <LocalNodeAccess /> : null}{instance.mobile ? null : refresh}</Space>}>
    <Tabs className="tr-workbench-tabs tr-trading-modes" activeKey={mode} onChange={(value) => setMode(value as TradingMode)}
      tabBarExtraContent={instance.mobile ? { right: refresh } : undefined}
      items={(["paper", "live"] as const).map(key => ({
        key,
        label: t(`trading.${key}`),
        children: mode === key ? <ClientBrokerAccounts mode={key} /> : null,
      }))} />
    <Collapse className="tr-trading-manager" expandIconPosition="end" defaultActiveKey={bridgeAvailable ? [] : ["manager"]} items={[{
      key: "manager",
      showArrow: true,
      label: <Space><PlayCircleOutlined aria-hidden="true" />{t("dataSources.managerExecution")}</Space>,
      children: <Spin spinning={loading}>
        {error ? <Alert type="error" message={error} /> : capabilities ? <>
          <PropertyGroups groups={[{ key: "runtime", title: "", items: [
            { key: "engine", label: t("trading.engine"), value: snapshot.installed ? `NautilusTrader ${snapshot.version}`.trim() : t("trading.notInstalled") },
            { key: "status", label: t("jobs.status"), value: managerStatus,
              render: () => <Tag color={snapshot.available ? "blue" : "default"}>{t(`trading.${managerStatus}`)}</Tag> },
            ...(snapshot.reason ? [{ key: "reason", label: t("library.description"), value: t(`trading.reasons.${snapshot.reason}`, { defaultValue: snapshot.reason }) }] : []),
          ] }]} />
          <Collapse ghost items={[{ key: "capabilities", label: t("trading.capabilities"), children: <ResultView value={capabilities} /> }]} />
        </> : null}
      </Spin>,
    }]} />
  </FunctionPage>;
}
