import React, {useLayoutEffect, useRef, useState} from "react";
import {Alert, Button, Checkbox, Dropdown, Empty, Form, Input, Modal, Select, Spin, Tag} from "antd";
import {ArrowLeftOutlined, DatabaseOutlined, DownloadOutlined, EllipsisOutlined, PlusOutlined, ReloadOutlined} from "@ant-design/icons";
import {useTranslation} from "react-i18next";
import {hasDataSourceBridge, sourceCredentialPayload, type BrokerMode, type SourceConnection} from "../data-source-bridge.ts";
import {useDataSources} from "./use-data-sources.ts";
import "./data-source-settings.css";
import {SettingsFields} from "./settings-fields.tsx";

export function DataSourceSettings(): React.ReactElement {
  const {t} = useTranslation();
  const sources = useDataSources();
  const [editor, setEditor] = useState<SourceConnection | null | false>(false);
  const [busy, setBusy] = useState("");
  const [form] = Form.useForm();
  const editorHeading = useRef<HTMLHeadingElement>(null);
  const sourceActions = useRef(new Map<string, HTMLButtonElement>());
  const editorTrigger = useRef<HTMLElement | null>(null);
  const editing = editor !== false;
  useLayoutEffect(() => {
    if (editing) editorHeading.current?.focus();
    else {
      editorTrigger.current?.focus();
      editorTrigger.current = null;
    }
  }, [editing]);
  const provider = Form.useWatch("provider", form) as string | undefined;
  const modes = (Form.useWatch("modes", form) ?? []) as BrokerMode[];
  const presets = sources.snapshot?.presets ?? [];
  const preset = presets.find(item => item.id === provider);
  const presetNames = new Map(presets.map(item => [item.id, item.name]));
  if (!hasDataSourceBridge(window)) return <></>;

  const select = (id: string) => {
    const choice = presets.find(item => item.id === id);
    form.resetFields(["adapter_credentials"]);
    form.setFieldsValue({name: choice?.name, modes: [choice?.account_modes?.[0] ?? "paper"]});
  };
  const open = (source: SourceConnection | null, trigger?: HTMLElement | null) => {
    form.resetFields();
    const id = source?.provider ?? presets[0]?.id;
    if (!id) return;
    form.setFieldValue("provider", id);
    select(id);
    if (source) form.setFieldsValue({name: source.name, modes: source.accounts.map(account => account.mode)});
    editorTrigger.current = trigger ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    setEditor(source);
  };
  const closeEditor = () => {
    form.resetFields();
    setEditor(false);
  };
  const perform = async (action: string, body: Record<string, unknown>, key = action) => {
    setBusy(key);
    try {
      await sources.perform(action, body);
      if (action === "save") closeEditor();
    } catch {
      // The source store exposes errors to both this panel and the editor.
    } finally {
      setBusy("");
    }
  };
  const save = (values: {name: string; provider: string; modes: BrokerMode[]; adapter_credentials?: Record<BrokerMode, Record<string, unknown>>}) => {
    const choice = presets.find(item => item.id === values.provider);
    if (!choice) return;
    const credentials = sourceCredentialPayload(choice, values.modes, values.adapter_credentials ?? {});
    void perform("save", {provider: choice.id, name: values.name, modes: values.modes,
      ...(editor ? {id: editor.id} : {}), credentials});
  };
  const credentialFields = preset?.credential_fields ?? [];
  const error = sources.error ? <Alert type="error" showIcon message={t(`dataSources.errors.${sources.error}`, {
    defaultValue: t("dataSources.requestFailed"),
  })}/> : null;
  return <section className="tr-data-source-settings" aria-label={t("dataSources.title")}>
    <div hidden={editing}>
      <div className="tr-data-sources-toolbar">
        <Button type="primary" icon={<PlusOutlined/>} disabled={!presets.length || !!busy} onClick={() => open(null)}>{t("dataSources.add")}</Button>
        {sources.canInstall ? <Button icon={<DownloadOutlined />} loading={busy === "install_connector"} disabled={!!busy}
          onClick={() => void perform("install_connector", {})}>{t("dataSources.installConnector")}</Button> : null}
        <Button type="text" className="tr-data-source-refresh" icon={<ReloadOutlined/>} aria-label={t("configuration.reload")} title={t("configuration.reload")} disabled={!!busy || sources.loading} onClick={sources.reload}/>
      </div>
      {error}
      <Spin spinning={sources.loading}>
        {sources.snapshot?.connections.length ? <div className="tr-data-source-list">
          {sources.snapshot.connections.map(source => <section className="tr-settings-card" key={source.id}>
            <header className="tr-data-source-heading">
              <div className="tr-data-source-title"><DatabaseOutlined aria-hidden="true" /><div>
                <h3>{source.name}</h3>
                {presetNames.get(source.provider) !== source.name ?
                  <small>{presetNames.get(source.provider) ?? source.provider}</small> : null}
              </div></div>
              <Dropdown trigger={["click"]} disabled={!!busy} menu={{items: [
                {key: "edit", label: t("dataSources.edit")},
                {key: "remove", label: t("dataSources.remove"), danger: true},
              ], onClick: ({key}) => {
                if (key === "edit") open(source, sourceActions.current.get(source.id));
                else Modal.confirm({
                  title: t("dataSources.removeTitle"), okText: t("dataSources.remove"),
                  cancelText: t("dataSources.cancel"), okButtonProps: {danger: true},
                  onOk: () => perform("remove", {id: source.id}),
                });
              }}}>
                <Button ref={element => {
                  if (element instanceof HTMLButtonElement) sourceActions.current.set(source.id, element);
                  else sourceActions.current.delete(source.id);
                }} type="text" icon={<EllipsisOutlined />} aria-label={`${source.name} · ${t("jobs.action")}`} />
              </Dropdown>
            </header>
            <SettingsFields items={source.accounts.map(account => ({
              key: account.id,
              label: <span className="tr-data-source-account">
                <span>{t(`dataSources.${account.mode}`)}</span>
                {account.accountMask ? <small>{account.accountMask}</small> : null}
              </span>,
              value: account,
              render: () => <div className="tr-data-source-account-actions">
                <Tag color={account.connection === "reachable" ? "green" : account.connection === "failed" ? "red" : undefined}>{t(`dataSources.${account.connection}`, {defaultValue: t("dataSources.not_checked")})}</Tag>
                <Button size="small" loading={busy === account.id} disabled={!!busy && busy !== account.id}
                  onClick={() => void perform("probe", {account_id: account.id}, account.id)}>{t("dataSources.check")}</Button>
              </div>,
            }))}/>
          </section>)}
        </div> : sources.snapshot ? <Empty className="tr-data-source-empty" image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("dataSources.empty")}/> : <div className="tr-data-source-pending" />}
      </Spin>
    </div>
    <div className="tr-source-editor" hidden={!editing}>
      <header className="tr-source-editor-heading">
        <Button type="text" icon={<ArrowLeftOutlined />} disabled={!!busy} aria-label={t("back")} onClick={closeEditor} />
        <h3 tabIndex={-1} ref={editorHeading}>{t(editor ? "dataSources.edit" : "dataSources.add")}</h3>
      </header>
      {editing ? error : null}
      <Form form={form} size="middle" layout="vertical" onFinish={save} autoComplete="off" preserve={false}>
        <div className="tr-source-editor-basics"><Form.Item name="provider" label={t("dataSources.type")} rules={[{required: true}]}>
          <Select disabled={Boolean(editor)} options={presets.map(item => ({value: item.id, label: item.name}))} onChange={select}/>
        </Form.Item>
        <Form.Item name="name" label={t("dataSources.name")} rules={[{required: true, max: 64}]}><Input/></Form.Item></div>
        <Form.Item name="modes" label={t("dataSources.accounts")} rules={[{required: true}]} className="tr-source-editor-modes">
          <Checkbox.Group className="tr-source-modes" options={(preset?.account_modes ?? ["paper", "live"]).map(value => ({
            value, label: t(`dataSources.${value}`),
          }))}/>
        </Form.Item>
        {credentialFields.length && modes.length ? <div className="tr-source-credential-groups">{modes.map(mode => <fieldset key={mode} className="tr-source-credentials">
          <legend>{t(`dataSources.${mode}`)}</legend>
          {editor && editor.accounts.some(account => account.mode === mode) ? <p>{t("dataSources.keep")}</p> : null}
          {credentialFields.map(field => <Form.Item
            key={field.id} name={["adapter_credentials", mode, field.id]} label={field.label}
            rules={[{required: !editor || !editor.accounts.some(account => account.mode === mode), max: 4096}]}>
            {field.secret === false ? <Input autoComplete="off"/> : <Input.Password autoComplete="new-password"/>}
          </Form.Item>)}
        </fieldset>)}</div> : null}
        <div className="tr-source-editor-actions">
          <Button disabled={!!busy} onClick={closeEditor}>{t("dataSources.cancel")}</Button>
          <Button type="primary" htmlType="submit" loading={busy === "save"}>{t("dataSources.save")}</Button>
        </div>
      </Form>
    </div>
  </section>;
}
