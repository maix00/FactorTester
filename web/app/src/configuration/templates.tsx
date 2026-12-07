import React, { useEffect, useRef, useState } from "react";
import { Alert, Button, Empty, Input, Modal, Pagination, Radio, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { formatDate } from "../format.ts";
import { request } from "./api.ts";
import type { JSONObject } from "./draft.ts";
import "./templates.css";

type Configuration = { payload: JSONObject; execution_plan?: JSONObject; revision: number };
type Template = { configuration_id: string; name: string; revision: number; updated_at: number; schema_version: number };
type TemplatePage = { templates: Template[]; page: number; page_size: number; total: number };
type Action = "apply" | "create" | "overwrite" | "remove";
const endpoint = "/api/test-authoring/configuration-templates";

export function ConfigurationTemplates({ workspace, revision, dirty, onClose, onApplied }: {
  workspace: string;
  revision: number;
  dirty: boolean;
  onClose: () => void;
  onApplied: (value: Configuration) => void;
}): React.ReactElement {
  const { t } = useTranslation();
  const [dialog, context] = Modal.useModal();
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState("");
  const [data, setData] = useState<TemplatePage>();
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [name, setName] = useState("");
  const [selectedID, setSelectedID] = useState("");
  const [epoch, setEpoch] = useState(0);
  const [busy, setBusy] = useState<Action>();
  const operation = useRef(false);
  const selected = data?.templates.find(row => row.configuration_id === selectedID);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ view: "summary", page: String(page), page_size: "8", q: query });
    setLoading(true);
    setLoadError("");
    void request(`${endpoint}?${params}`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setData(value); })
      .catch(reason => { if (!controller.signal.aborted) setLoadError(String(reason.message || reason)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [page, query, epoch]);

  const act = async (action: Action): Promise<void> => {
    if (operation.current || (action !== "create" && !selected) ||
        ((action === "create" || action === "overwrite") && dirty)) return;
    operation.current = true;
    setBusy(action);
    setActionError("");
    try {
      if ((action === "apply" && dirty) || action === "overwrite" || action === "remove") {
        const confirmed = await dialog.confirm({
          title: t(`configurationTemplates.confirm.${action}`, { name: selected?.name }),
          okText: t(`configurationTemplates.${action}`),
          okButtonProps: { danger: action === "remove" }, cancelText: t("configuration.cancel"),
        });
        if (!confirmed) return;
      }
      const configURL = `/api/test-authoring/workspaces/${encodeURIComponent(workspace)}/configuration`;
      const itemURL = selected && `${endpoint}/${encodeURIComponent(selected.configuration_id)}`;
      if (action === "apply" && selected) {
        const result = await request(`${configURL}/load-template`, {
          method: "POST",
          body: JSON.stringify({ configuration_id: selected.configuration_id, expected_revision: revision,
            expected_template_revision: selected.revision }),
        });
        onApplied(result.configuration);
        return;
      }
      if (action === "create") {
        await request(`${configURL}/templates`, {
          method: "POST", body: JSON.stringify({ name: name.trim(), expected_source_revision: revision }),
        });
        setName("");
        setPage(1);
      } else if (action === "overwrite" && selected) {
        await request(itemURL!, {
          method: "PUT", body: JSON.stringify({ workspace_id: workspace, expected_source_revision: revision,
            expected_template_revision: selected.revision }),
        });
      } else if (action === "remove" && selected) {
        await request(`${itemURL}?expected_template_revision=${selected.revision}`, { method: "DELETE" });
        setSelectedID("");
      }
      setEpoch(value => value + 1);
    } catch (reason) {
      const error = reason as Error & { code?: string };
      if (error.code === "template_revision_changed") {
        setSelectedID("");
        setEpoch(value => value + 1);
        setActionError(t("configurationTemplates.templateChanged"));
      } else {
        setActionError(error.code === "workspace_revision_changed"
          ? t("configurationTemplates.workspaceChanged") : String(error.message || error));
      }
    } finally {
      operation.current = false;
      setBusy(undefined);
    }
  };

  return <Modal open centered title={t("configurationTemplates.title")} onCancel={onClose} width={590}
    closable={!busy} keyboard={!busy} maskClosable={!busy} footer={null}>
    {context}
    <div className="tr-template-library">
      {actionError ? <Alert type="error" showIcon message={actionError} /> : null}
      <Input.Search allowClear maxLength={160} aria-label={t("configurationTemplates.search")}
        placeholder={t("configurationTemplates.search")} disabled={!!busy} onSearch={value => {
          setSelectedID(""); setPage(1); setQuery(value.trim());
        }} />
      {loadError ? <Alert type="error" showIcon message={loadError}
        action={<Button size="small" onClick={() => setEpoch(value => value + 1)}>{t("retry")}</Button>} />
        : <Spin spinning={loading}>
          {data?.templates.length ? <Radio.Group className="tr-template-list" value={selectedID}
            aria-label={t("configurationTemplates.title")} disabled={!!busy || loading}
            onChange={event => setSelectedID(event.target.value)}>
            {data.templates.map(row => <Radio key={row.configuration_id} value={row.configuration_id}>
              <span className="tr-template-row">
                <strong>{row.name}</strong>
                <span>{formatDate(row.updated_at, { dateStyle: "medium", timeStyle: "short" })}</span>
              </span>
            </Radio>)}
          </Radio.Group> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("configurationTemplates.empty")} />}
        </Spin>}
      {data && data.total > data.page_size ? <Pagination simple size="small" current={data.page}
        pageSize={data.page_size} total={data.total} disabled={!!busy || loading} onChange={value => {
          setSelectedID(""); setPage(value);
        }} /> : null}
      <div className="tr-template-actions">
        <Button type="text" danger disabled={!selected || !!busy || loading || !!loadError} loading={busy === "remove"}
          onClick={() => void act("remove")}>{t("configurationTemplates.remove")}</Button>
        <Button disabled={!selected || dirty || !!busy || loading || !!loadError} loading={busy === "overwrite"}
          onClick={() => void act("overwrite")}>{t("configurationTemplates.overwrite")}</Button>
        <Button type="primary" disabled={!selected || !!busy || loading || !!loadError} loading={busy === "apply"}
          onClick={() => void act("apply")}>{t("configurationTemplates.apply")}</Button>
      </div>
      <div className="tr-template-save">
        <form className="tr-template-create" onSubmit={event => {
          event.preventDefault();
          if (name.trim()) void act("create");
        }}>
          <Input aria-label={t("configurationTemplates.name")} placeholder={t("configurationTemplates.name")}
            value={name} maxLength={120} disabled={!!busy || dirty} onChange={event => setName(event.target.value)} />
          <Button htmlType="submit" disabled={!name.trim() || !!busy || dirty}
            loading={busy === "create"}>{t("configurationTemplates.create")}</Button>
        </form>
        {dirty ? <p className="tr-template-hint">{t("configurationTemplates.saveDraftFirst")}</p> : null}
      </div>
    </div>
  </Modal>;
}
