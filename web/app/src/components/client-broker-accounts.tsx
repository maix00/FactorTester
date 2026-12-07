import React, {useState} from "react";
import {Alert, Button, Card, Checkbox, Drawer, Dropdown, Empty, Input, Modal, Space, Spin, Tag, Tooltip} from "antd";
import {DatabaseOutlined, EllipsisOutlined, PlusOutlined, WalletOutlined} from "@ant-design/icons";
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

  const accountActions = (row: typeof attached[number]) => {
    const available = operations.get(row.provider) ?? [];
    const actions = [
      {key: "quote", label: t("dataSources.checkQuote"), allowed: available.includes("quote")},
      {key: "account_snapshot", label: t("dataSources.accountSnapshot"), allowed: available.includes("account_snapshot")},
      {key: "account_reconcile", label: t("dataSources.checkBrokerOrders"), allowed: available.includes("account_reconcile")},
      {key: "detach", label: t("dataSources.detach"), allowed: true, danger: true},
    ].filter(item => item.allowed);
    return <Space size={6}>
      <Button size="small" loading={busy === row.id} disabled={!!busy && busy !== row.id}
        onClick={() => void perform("probe", {account_id: row.id}, row.id)}>{t("dataSources.check")}</Button>
      <Dropdown trigger={["click"]} disabled={!!busy} menu={{items: actions, onClick: ({key}) => {
        if (key === "quote") {
          setInstrument("");
          setQuoteAccount(row.id);
          return;
        }
        const payload = key === "detach" ? {account_ids: [row.id]} : {account_id: row.id};
        void perform(key, payload, key);
      }}}>
        <Button type="text" size="small" icon={<EllipsisOutlined />} aria-label={t("jobs.action")} aria-haspopup="menu" />
      </Dropdown>
    </Space>;
  };

  const addAccount = <Button type="primary" disabled={sources.loading} icon={<PlusOutlined aria-hidden="true" />} onClick={() => setOpen(true)}>{t("dataSources.addAccount")}</Button>;
  return <div className="tr-broker-workspace"><Card className="tr-broker-accounts" title={<h2>{t(`dataSources.${mode}`)}</h2>} extra={<Space wrap size={8}>
    <Button type="text" icon={<DatabaseOutlined aria-hidden="true" />} onClick={() => setSetupOpen(true)}>{t("dataSources.title")}</Button>
    {attached.length || error ? addAccount : null}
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
      {title: t("jobs.action"), key: "actions", align: "right" as const, render: (_: unknown, row: typeof attached[number]) => accountActions(row)},
    ]} />) : sources.loading ? <div className="tr-broker-empty"><Spin /></div> :
      !error ? <Empty className="tr-broker-empty" image={<WalletOutlined aria-hidden="true" />}
        description={t("dataSources.noAttachedAccounts")}>{addAccount}</Empty> : null}
    <Modal open={open} width={640} title={t("dataSources.selectAccount")}
      okText={t("dataSources.addAccount")} cancelText={t("dataSources.cancel")} onCancel={() => {setOpen(false); setSelected([]);}}
      onOk={() => void perform("attach", {account_ids: selectedIDs}, "attach")}
      okButtonProps={{disabled: !selectedIDs.length || Boolean(busy), loading: busy === "attach"}} destroyOnHidden>
      {error}
      {candidates.length ? mobile ? <div className="tr-broker-candidates" role="group" aria-label={t("dataSources.accounts")}>
        {candidates.map(row => <Checkbox key={row.id} checked={selectedIDs.includes(row.id)} onChange={({target}) =>
          setSelected(keys => target.checked ? [...keys, row.id] : keys.filter(key => key !== row.id))
        }>
          <span className="tr-broker-candidate-main">
            <span>{[row.sourceName, row.accountMask].filter(Boolean).join(" · ")}</span>
            {connectionBadge(row.connection)}
          </span>
          {row.bundle ? <small>{row.bundle.bundle_id} · {row.bundle.installation_id}</small> : null}
        </Checkbox>)}
      </div> : <TRDataTable rows={candidates} rowKey="id" columns={columns} loading={sources.loading} pagination={pagination(candidates.length)}
        rowSelection={{selectedRowKeys: selectedIDs, onChange: setSelected}}/> :
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("dataSources.noAccountCandidates")}/>}
    </Modal>
    <Modal open={quoteAccount !== null} title={t("dataSources.checkQuote")}
      okText={t("dataSources.checkQuote")} cancelText={t("dataSources.cancel")} onCancel={() => setQuoteAccount(null)}
      onOk={() => void perform("quote", {account_id: quoteAccount, instrument: instrument.trim()}, "quote")}
      okButtonProps={{disabled: !instrument.trim() || Boolean(busy), loading: busy === "quote"}} destroyOnHidden>
      <Input value={instrument} placeholder={t("dataSources.symbol")} aria-label={t("dataSources.symbol")}
        maxLength={64} onChange={event => setInstrument(event.target.value)}/>
    </Modal>
    <Drawer open={setupOpen} rootClassName="tr-source-drawer" title={t("dataSources.title")} width="min(640px, 100vw)"
      onClose={() => setSetupOpen(false)} destroyOnHidden>
      <DataSourceSettings/>
    </Drawer>
  </Card>
    {mode === "paper" ? <PaperOrderPanel request={sources.perform} accounts={attached
      .filter(row => operations.get(row.provider)?.includes("paper_submit") &&
                     operations.get(row.provider)?.includes("paper_order"))
      .map(row => ({id: row.id, label: [row.sourceName, row.accountMask].filter(Boolean).join(" · "),
        canCancel: operations.get(row.provider)?.includes("paper_cancel") === true}))}/> : null}
  </div>;
}
