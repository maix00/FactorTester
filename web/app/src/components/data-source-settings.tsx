import React, {useLayoutEffect, useRef, useState} from "react";
import {Alert, Button, Checkbox, Empty, Form, Input, Modal, Select, Space, Spin, Tag} from "antd";
import {ArrowLeftOutlined, DatabaseOutlined, DownloadOutlined, EditOutlined, PlusOutlined, ReloadOutlined} from "@ant-design/icons";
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
  const open = (source: SourceConnection | null) => {
    form.resetFields();
    const id = source?.provider ?? presets[0]?.id;
    if (!id) return;
    form.setFieldValue("provider", id);
    select(id);
    if (source) form.setFieldsValue({name: source.name, modes: source.accounts.map(account => account.mode)});
    editorTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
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
  const error = sources.error ? <Alert type="error" message={t(`dataSources.errors.${sources.error}`, {
    defaultValue: t("dataSources.requestFailed"),
  })}/> : null;
  return <section aria-label={t("dataSources.title")}>
    <div hidden={editing}>
      <div className="tr-data-sources-toolbar">
        <Button type="primary" icon={<PlusOutlined/>} disabled={!presets.length || !!busy} onClick={() => open(null)}>{t("dataSources.add")}</Button>
        {sources.canInstall ? <Button icon={<DownloadOutlined />} loading={busy === "install_connector"} disabled={!!busy}
          onClick={() => void perform("install_connector", {})}>{t("dataSources.installConnector")}</Button> : null}
        <Button type="text" className="tr-data-source-refresh" icon={<ReloadOutlined/>} aria-label={t("configuration.reload")} onClick={sources.reload}/>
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
              <Space size={4} wrap className="tr-data-source-actions">
              <Button type="text" icon={<EditOutlined />} disabled={!!busy} onClick={() => open(source)}>{t("dataSources.edit")}</Button>
              <Button type="text" danger disabled={!!busy} onClick={() => Modal.confirm({
                title: t("dataSources.removeTitle"), okText: t("dataSources.remove"),
                cancelText: t("dataSources.cancel"), okButtonProps: {danger: true}, onOk: () => perform("remove", {id: source.id}),
              })}>{t("dataSources.remove")}</Button>
            </Space></header>
            <SettingsFields items={source.accounts.map(account => ({
              key: account.id, label: t(`dataSources.${account.mode}`), value: account,
              render: () => <Space size={8} wrap>
                <Tag color={account.connection === "reachable" ? "green" : account.connection === "failed" ? "red" : undefined}>{t(`dataSources.${account.connection}`, {defaultValue: t("dataSources.not_checked")})}</Tag>
                <Button size="small" loading={busy === account.id} disabled={!!busy && busy !== account.id}
                  onClick={() => void perform("probe", {account_id: account.id}, account.id)}>{t("dataSources.check")}</Button>
              </Space>,
            }))}/>
          </section>)}
        </div> : <Empty className="tr-data-source-empty" image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("dataSources.empty")}/>}
      </Spin>
    </div>
    <div className="tr-source-editor" hidden={!editing}>
      <header className="tr-source-editor-heading">
        <Button type="text" icon={<ArrowLeftOutlined />} disabled={!!busy} aria-label={t("back")} onClick={closeEditor} />
        <h3 tabIndex={-1} ref={editorHeading}>{t(editor ? "dataSources.edit" : "dataSources.add")}</h3>
      </header>
      {editing ? error : null}
      <Form form={form} size="middle" layout="vertical" onFinish={save} autoComplete="off" preserve={false}>
        <Form.Item name="provider" label={t("dataSources.type")} rules={[{required: true}]}>
          <Select disabled={Boolean(editor)} options={presets.map(item => ({value: item.id, label: item.name}))} onChange={select}/>
        </Form.Item>
        <Form.Item name="name" label={t("dataSources.name")} rules={[{required: true, max: 64}]}><Input/></Form.Item>
        <Form.Item name="modes" label={t("dataSources.accounts")} rules={[{required: true}]}>
          <Checkbox.Group options={(preset?.account_modes ?? ["paper", "live"]).map(value => ({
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
