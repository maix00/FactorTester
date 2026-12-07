import React, { useEffect, useRef, useState } from "react";
import { Alert, Button, Form, Input, Modal, Popconfirm, Space } from "antd";
import { useTranslation } from "react-i18next";
import { request } from "../configuration/api.ts";
import { formatDate } from "../format.ts";
import { jobURL, supplementalJobPageArgs, type JobReference } from "../job-model.ts";
import { usePageInstance } from "../page-instance.ts";
import { TRDataTable } from "./data-table.tsx";

type Analysis = { tab_id: string; title: string; source?: string; updated_at: number };
type Editor = { saved?: Analysis; title: string; source: string };
type Listing = { analyses: Analysis[]; can_manage: boolean; can_run: boolean };

export function JobCustomAnalyses({ job }: { job: JobReference }): React.ReactElement {
  const { t } = useTranslation();
  const { active, open } = usePageInstance();
  const [listing, setListing] = useState<Listing>();
  const [editor, setEditor] = useState<Editor>();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [editorError, setEditorError] = useState("");
  const pending = useRef<AbortController | null>(null);
  const collectionURL = jobURL(job, "/custom-analyses");
  useEffect(() => () => pending.current?.abort(), []);
  useEffect(() => {
    if (active === false) return;
    const controller = new AbortController();
    setError("");
    void request(collectionURL, { signal: controller.signal }).then(value => {
      if (controller.signal.aborted) return;
      if (!Array.isArray(value.analyses)) throw new Error(t("jobOutputs.unavailable"));
      setListing(value);
    }).catch(reason => {
      if (!controller.signal.aborted) setError(String(reason.message || reason));
    });
    return () => controller.abort();
  }, [active, collectionURL, revision, t]);

  const itemURL = (item: Analysis): string =>
    jobURL(job, `/custom-analyses/${encodeURIComponent(item.tab_id)}`);
  const edit = (item?: Analysis): void => {
    setEditorError("");
    setEditor({ saved: item, title: item?.title || "", source: item?.source ?? "result = {}" });
  };
  const operate = async (
    operation: string, url: string, options: RequestInit,
    onSuccess: (response: any) => void, reportError = setError,
  ): Promise<void> => {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(operation);
    reportError("");
    try {
      const response = await request(url, { ...options, signal: controller.signal });
      if (!controller.signal.aborted) onSuccess(response);
    } catch (reason) {
      if (!controller.signal.aborted) reportError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setBusy("");
    }
  };
  const save = (): void => {
    if (!editor || !listing?.can_manage || !editor.title.trim() || !editor.source.trim()) return;
    const saved = editor.saved;
    void operate("save", saved ? itemURL(saved) : collectionURL, {
      method: saved ? "PATCH" : "POST",
      body: JSON.stringify({ title: editor.title, source: editor.source, expected_updated_at: saved?.updated_at }),
    }, response => {
      const updated: Analysis | undefined = response.analysis;
      if (!updated?.tab_id || typeof updated.updated_at !== "number") throw new Error(t("jobOutputs.unavailable"));
      setListing(current => current && ({
        ...current,
        analyses: saved ? current.analyses.map(item => item.tab_id === saved.tab_id ? updated : item)
          : [updated, ...current.analyses],
      }));
      setEditor(undefined);
      setPage(1);
    }, setEditorError);
  };
  const run = (item: Analysis): void => {
    void operate(`run:${item.tab_id}`, jobURL(job, "/supplementals"), {
      method: "POST",
      body: JSON.stringify({ kind: "custom_python_analysis", params: {
        tab_id: item.tab_id, expected_updated_at: item.updated_at,
      } }),
    }, value => {
      if (typeof value.job?.job_id !== "string" || !value.job.job_id) throw new Error(t("jobOutputs.unavailable"));
      open("job-detail", supplementalJobPageArgs(job, value.job));
    });
  };
  const remove = (item: Analysis): void => {
    void operate("delete", itemURL(item), { method: "DELETE" }, () => {
      setListing(current => current && ({
        ...current, analyses: current.analyses.filter(row => row.tab_id !== item.tab_id),
      }));
      setPage(1);
    });
  };
  const editable = listing?.can_manage === true;
  const rows = listing?.analyses ?? [];

  return <div className="tr-custom-analyses">
    <Space wrap className="tr-job-output-actions">
      {editable ? <Button type="primary" disabled={!!busy} onClick={() => edit()}>{t("customAnalysis.create")}</Button> : null}
      <Button disabled={!!busy} onClick={() => setRevision(value => value + 1)}>{t("configuration.reload")}</Button>
    </Space>
    {error ? <Alert type="error" showIcon message={error} /> : null}
    <TRDataTable<Analysis> rows={rows} rowKey="tab_id" loading={!listing && !error} clientFiltering
      pagination={{ page, pageSize, total: rows.length, hideOnSinglePage: true,
        onChange: (next, size) => { setPage(size === pageSize ? next : 1); setPageSize(size); },
      }} columns={[
        { title: t("customAnalysis.name"), dataIndex: "title" },
        { title: t("jobs.updated"), key: "updated", render: (_, item) =>
          formatDate(item.updated_at, { dateStyle: "short", timeStyle: "short" }) },
        { title: t("jobs.action"), key: "actions", render: (_, item) => <Space wrap>
          {typeof item.source === "string" ? <Button size="small" disabled={!!busy} onClick={() => edit(item)}>
            {t(editable ? "customAnalysis.edit" : "customAnalysis.view")}
          </Button> : null}
          {listing?.can_run ? <Button size="small" disabled={!!busy} loading={busy === `run:${item.tab_id}`}
            onClick={() => run(item)}>{t("configuration.run")}</Button> : null}
          {editable ? <Popconfirm title={t("customAnalysis.confirmDelete")} okText={t("quota.delete")}
            cancelText={t("configuration.cancel")} onConfirm={() => remove(item)}>
            <Button size="small" danger type="text" disabled={!!busy}>{t("customAnalysis.delete")}</Button>
          </Popconfirm> : null}
        </Space> },
      ]} />
    <Modal open={!!editor} title={t(!editor?.saved ? "customAnalysis.create" : editable ? "customAnalysis.edit" : "customAnalysis.view")}
      onCancel={() => setEditor(undefined)} closable={busy !== "save"} maskClosable={false}
      keyboard={busy !== "save"} cancelButtonProps={{ disabled: busy === "save" }}
      okText={t("configuration.save")} cancelText={t("configuration.cancel")}
      okButtonProps={{ disabled: !editable || !editor?.title.trim() || !editor?.source.trim() }}
      confirmLoading={busy === "save"} onOk={save}>
      {editorError ? <Alert type="error" showIcon message={editorError} /> : null}
      {editor ? <Form layout="vertical" disabled={!editable || !!busy}>
        <Form.Item label={t("customAnalysis.name")} required>
          <Input aria-label={t("customAnalysis.name")} maxLength={120} value={editor.title}
            onChange={event => setEditor({ ...editor, title: event.target.value })} />
        </Form.Item>
        <Form.Item label={t("customAnalysis.source")} required>
          <Input.TextArea aria-label={t("customAnalysis.source")} className="tr-custom-analysis-source"
            rows={10} spellCheck={false} value={editor.source}
            onChange={event => setEditor({ ...editor, source: event.target.value })} />
        </Form.Item>
      </Form> : null}
    </Modal>
  </div>;
}
