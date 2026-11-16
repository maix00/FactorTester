import React, {useState} from "react";
import {Alert, Button, Card, Drawer, Empty, Modal, Space, Tag, Tooltip} from "antd";
import {useTranslation} from "react-i18next";
import {brokerAccountRows, hasDataSourceBridge, type BrokerMode, type ClientBundleInstallation} from "../data-source-bridge.ts";
import {DataSourceSettings} from "./data-source-settings.tsx";
import {useDataSources} from "./use-data-sources.ts";
import {TRDataTable} from "./data-table.tsx";

export function ClientBrokerAccounts({mode}: {mode: BrokerMode}): React.ReactElement {
  const {t} = useTranslation();
  const sources = useDataSources();
  const [open, setOpen] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);
  const [selected, setSelected] = useState<React.Key[]>([]);
  const [busy, setBusy] = useState("");
  if (!hasDataSourceBridge(window)) return <></>;

  const rows = brokerAccountRows(sources.snapshot, mode);
  const attached = rows.filter(row => row.attached);
  const candidates = rows.filter(row => !row.attached);
  const eligible = new Set(candidates.map(row => row.id));
  const selectedIDs = selected.filter(key => typeof key === "string" && eligible.has(key));
  const pagination = (total: number) => ({
    page: 1, pageSize: Math.max(total, 1), total, hideOnSinglePage: true, onChange: () => undefined,
  });
  const perform = async (action: string, payload: Record<string, unknown>, id: string) => {
    setBusy(id);
    try {
      await sources.perform(action, payload);
      if (action === "attach") {
        setOpen(false);
        setSelected([]);
      }
    } catch {
      // The shared source store exposes the error in this card and its picker.
    } finally {
      setBusy("");
    }
  };
  const columns = [
    {title: t("dataSources.source"), dataIndex: "sourceName"},
    {title: t("dataSources.bundle"), dataIndex: "bundle", render: (bundle?: ClientBundleInstallation) =>
      bundle ? <Tooltip title={bundle.installation_id}><Tag>{bundle.bundle_id}</Tag></Tooltip> : "—"},
    {title: t("dataSources.accounts"), dataIndex: "accountMask", render: (mask: string) =>
      mask || t(`dataSources.${mode}`)},
    {title: t("dataSources.connection"), dataIndex: "connection", render: (status: string) =>
      <Tag color={status === "reachable" ? "green" : status === "failed" ? "red" : "default"}>
        {t(`dataSources.${status}`, {defaultValue: t("dataSources.not_checked")})}
      </Tag>},
  ];
  const error = sources.error ? <Alert type="error" message={t(`dataSources.errors.${sources.error}`, {
    defaultValue: t("dataSources.requestFailed"),
  })}/> : null;

  return <Card title={t(`dataSources.${mode}`)} extra={<Space wrap>
    <Button onClick={() => setSetupOpen(true)}>{t("dataSources.title")}</Button>
    <Button onClick={() => setOpen(true)}>{t("dataSources.addAccount")}</Button>
  </Space>}>
    {error}
    {attached.length ? <TRDataTable rows={attached} rowKey="id" loading={sources.loading} pagination={pagination(attached.length)} columns={[
      ...columns,
      {title: "", key: "actions", render: (_: unknown, row: typeof attached[number]) => <Space wrap>
        <Button size="small" loading={busy === row.id} disabled={!!busy && busy !== row.id}
          onClick={() => void perform("probe", {account_id: row.id}, row.id)}>{t("dataSources.check")}</Button>
        <Button type="text" size="small" disabled={!!busy}
          onClick={() => void perform("detach", {account_ids: [row.id]}, "detach")}>{t("dataSources.detach")}</Button>
      </Space>},
    ]}/> : <Empty description={t("dataSources.noAttachedAccounts")}/>}
    <Modal open={open} title={t("dataSources.selectAccount")} onCancel={() => {setOpen(false); setSelected([]);}}
      onOk={() => void perform("attach", {account_ids: selectedIDs}, "attach")}
      okButtonProps={{disabled: !selectedIDs.length || Boolean(busy), loading: busy === "attach"}} destroyOnHidden>
      {error}
      {candidates.length ? <TRDataTable rows={candidates} rowKey="id" columns={columns} loading={sources.loading} pagination={pagination(candidates.length)}
        rowSelection={{selectedRowKeys: selectedIDs, onChange: setSelected}}/> :
        <Empty description={t("dataSources.noAccountCandidates")}/>}
    </Modal>
    <Drawer open={setupOpen} title={t("dataSources.title")} width="min(720px, 100vw)"
      onClose={() => setSetupOpen(false)} destroyOnHidden>
      <DataSourceSettings/>
    </Drawer>
  </Card>;
}
