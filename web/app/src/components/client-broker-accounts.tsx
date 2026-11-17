import React, {useState} from "react";
import {Alert, Button, Card, Drawer, Empty, Input, Modal, Space, Tag, Tooltip} from "antd";
import {DatabaseOutlined, PlusOutlined, WalletOutlined} from "@ant-design/icons";
import {useTranslation} from "react-i18next";
import {brokerAccountRows, hasDataSourceBridge, type BrokerMode, type ClientBundleInstallation} from "../data-source-bridge.ts";
import {DataSourceSettings} from "./data-source-settings.tsx";
import {useDataSources} from "./use-data-sources.ts";
import {TRDataTable} from "./data-table.tsx";
import {usePageInstance} from "../page-instance.ts";
import "./client-broker-accounts.css";
import {PaperOrderPanel} from "./paper-order-panel.tsx";

export function ClientBrokerAccounts({mode}: {mode: BrokerMode}): React.ReactElement {
  const {t} = useTranslation();
  const {mobile} = usePageInstance();
  const sources = useDataSources();
  const [open, setOpen] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);
  const [selected, setSelected] = useState<React.Key[]>([]);
  const [busy, setBusy] = useState("");
  const [quoteAccount, setQuoteAccount] = useState<string | null>(null);
  const [instrument, setInstrument] = useState("");
  const [readback, setReadback] = useState<{error: boolean; message: string} | null>(null);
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
      const result = await sources.perform(action, payload);
      if (action === "attach") {
        setOpen(false);
        setSelected([]);
      }
      if (action === "quote") {
        setReadback({error: !result.received, message: t(result.received ? "dataSources.received" : "dataSources.no_quote")});
        setQuoteAccount(null);
      }
      if (action === "account_snapshot") {
        setReadback({error: false, message: t("dataSources.snapshotCounts", {
          orders: result.orders_sample, positions: result.positions ?? result.stock_positions,
        })});
      }
      if (action === "account_reconcile") {
        setReadback({error: Number(result.missing_details) > 0, message: t("dataSources.reconciliationCounts", {
          checked: result.orders_checked, missing: result.missing_details, changed: result.changed_since_listing,
        })});
      }
    } catch {
      if (["quote", "account_snapshot", "account_reconcile"].includes(action)) {
        setReadback({error: true, message: t("dataSources.requestFailed")});
        setQuoteAccount(null);
      }
    } finally {
      setBusy("");
    }
  };
  const connectionBadge = (status: string) =>
    <Tag color={status === "reachable" ? "green" : status === "failed" ? "red" : "default"}>
      {t(`dataSources.${status}`, {defaultValue: t("dataSources.not_checked")})}
    </Tag>;
  const columns = [
    {title: t("dataSources.source"), dataIndex: "sourceName"},
    {title: t("dataSources.bundle"), dataIndex: "bundle", render: (bundle?: ClientBundleInstallation) =>
      bundle ? <Tooltip title={bundle.installation_id}><Tag>{bundle.bundle_id}</Tag></Tooltip> : "—"},
    {title: t("dataSources.accounts"), dataIndex: "accountMask", render: (mask: string) =>
      mask || t(`dataSources.${mode}`)},
    {title: t("dataSources.connection"), dataIndex: "connection", render: connectionBadge},
  ];
  const error = sources.error ? <Alert type="error" message={t(`dataSources.errors.${sources.error}`, {
    defaultValue: t("dataSources.requestFailed"),
  })}/> : null;
  const operations = new Map((sources.snapshot?.presets ?? []).map(preset => [preset.id, preset.operations ?? []]));

  const accountActions = (row: typeof attached[number]) => <Space wrap>
    <Button size="small" loading={busy === row.id} disabled={!!busy && busy !== row.id}
      onClick={() => void perform("probe", {account_id: row.id}, row.id)}>{t("dataSources.check")}</Button>
    {operations.get(row.provider)?.includes("quote") ? <Button size="small" disabled={!!busy}
      onClick={() => {setInstrument(""); setQuoteAccount(row.id);}}>{t("dataSources.checkQuote")}</Button> : null}
    {operations.get(row.provider)?.includes("account_snapshot") ? <Button size="small" disabled={!!busy}
      onClick={() => void perform("account_snapshot", {account_id: row.id}, "account_snapshot")}>{t("dataSources.accountSnapshot")}</Button> : null}
    {operations.get(row.provider)?.includes("account_reconcile") ? <Button size="small" disabled={!!busy}
      onClick={() => void perform("account_reconcile", {account_id: row.id}, "account_reconcile")}>{t("dataSources.checkBrokerOrders")}</Button> : null}
    <Button type="text" size="small" disabled={!!busy}
      onClick={() => void perform("detach", {account_ids: [row.id]}, "detach")}>{t("dataSources.detach")}</Button>
  </Space>;

  return <Card className="tr-broker-accounts" title={<Space><WalletOutlined aria-hidden="true" />{t(`dataSources.${mode}`)}</Space>} extra={<Space wrap size={8}>
    <Button icon={<DatabaseOutlined aria-hidden="true" />} onClick={() => setSetupOpen(true)}>{t("dataSources.title")}</Button>
    <Button type="primary" icon={<PlusOutlined aria-hidden="true" />} onClick={() => setOpen(true)}>{t("dataSources.addAccount")}</Button>
  </Space>}>
    {error}
    {readback ? <Alert type={readback.error ? "error" : "success"} message={readback.message} closable onClose={() => setReadback(null)}/> : null}
    {attached.length ? (mobile ? <ul className="tr-broker-account-list">
      {attached.map(row => <li key={row.id}>
        <div className="tr-broker-account-heading">
          <strong>{row.sourceName}{row.accountMask ? ` · ${row.accountMask}` : ""}</strong>
          {connectionBadge(row.connection)}
        </div>
        {row.bundle ? <div className="tr-broker-account-bundle">{row.bundle.bundle_id} · {row.bundle.installation_id}</div> : null}
        {accountActions(row)}
      </li>)}
    </ul> : <TRDataTable rows={attached} rowKey="id" loading={sources.loading} pagination={pagination(attached.length)} columns={[
      ...columns,
      {title: "", key: "actions", render: (_: unknown, row: typeof attached[number]) => accountActions(row)},
    ]} />) : <Empty description={t("dataSources.noAttachedAccounts")}/>}
    {mode === "paper" ? <PaperOrderPanel request={sources.perform} accounts={attached
      .filter(row => operations.get(row.provider)?.includes("paper_submit") &&
                     operations.get(row.provider)?.includes("paper_order"))
      .map(row => ({id: row.id, label: [row.sourceName, row.accountMask].filter(Boolean).join(" · "),
        canCancel: operations.get(row.provider)?.includes("paper_cancel") === true}))}/> : null}
    <Modal open={open} title={t("dataSources.selectAccount")} onCancel={() => {setOpen(false); setSelected([]);}}
      onOk={() => void perform("attach", {account_ids: selectedIDs}, "attach")}
      okButtonProps={{disabled: !selectedIDs.length || Boolean(busy), loading: busy === "attach"}} destroyOnHidden>
      {error}
      {candidates.length ? <TRDataTable rows={candidates} rowKey="id" columns={columns} loading={sources.loading} pagination={pagination(candidates.length)}
        rowSelection={{selectedRowKeys: selectedIDs, onChange: setSelected}}/> :
        <Empty description={t("dataSources.noAccountCandidates")}/>}
    </Modal>
    <Modal open={quoteAccount !== null} title={t("dataSources.checkQuote")} onCancel={() => setQuoteAccount(null)}
      onOk={() => void perform("quote", {account_id: quoteAccount, instrument: instrument.trim()}, "quote")}
      okButtonProps={{disabled: !instrument.trim() || Boolean(busy), loading: busy === "quote"}} destroyOnHidden>
      <Input value={instrument} placeholder={t("dataSources.symbol")} aria-label={t("dataSources.symbol")}
        maxLength={64} onChange={event => setInstrument(event.target.value)}/>
    </Modal>
    <Drawer open={setupOpen} title={t("dataSources.title")} width="min(720px, 100vw)"
      onClose={() => setSetupOpen(false)} destroyOnHidden>
      <DataSourceSettings/>
    </Drawer>
  </Card>;
}
