import React, { useEffect, useRef, useState } from "react";
import { Alert, Button, Empty, Modal, Select, Space, Spin } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import { useAuth } from "../auth.tsx";
import { JobDetail } from "../components/job-detail.tsx";
import { jobURL, type JobReference } from "../job-model.ts";
import { notify } from "../notifications/core.ts";
import { request } from "./api.ts";
import { executionManagerIDs } from "./execution-target-model.ts";
import { deleteWorkspaceHistory, previewWorkspaceHistory, readWorkspaceHistory, type HistoryScope } from "./workspace-job-history-api.ts";

type HistoryProps = { workspace: string; defaultManager: string; submitted: JobReference[]; onCleared: (server: string) => void };

export function WorkspaceJobHistory({ workspace, defaultManager, submitted, onCleared }: HistoryProps): React.ReactElement {
  const { session } = useAuth();
  const { t } = useTranslation();
  const [managers, setManagers] = useState<string[]>([]);
  const [selection, setSelection] = useState("");
  const authenticated = !!session?.username && !session.visitor_login;
  useEffect(() => {
    if (!authenticated) return;
    const controller = new AbortController();
    void request("/api/server/network-info", { signal: controller.signal }).then(info => {
      if (!controller.signal.aborted) setManagers(executionManagerIDs(info));
    }).catch(() => { /* the explicit Manager from the workspace remains usable */ });
    return () => controller.abort();
  }, [authenticated]);
  const manager = selection || defaultManager || managers[0] || "";
  const options = [...new Set([defaultManager, ...managers].filter(Boolean))];
  return <div className="tr-config-results">
    {authenticated && options.length > 1 ? <Select className="tr-history-manager" aria-label={t("workspaceHistory.manager")}
      value={manager} options={options.map(value => ({ value, label: value }))} onChange={setSelection} /> : null}
    <HistoryView key={JSON.stringify([workspace, manager, authenticated, session?.username])}
      scope={authenticated && manager ? { workspace, server: manager } : undefined}
      submitted={manager === defaultManager ? submitted : []} onCleared={onCleared} />
  </div>;
}

function HistoryView({ scope, submitted, onCleared }: {
  scope?: HistoryScope; submitted: JobReference[]; onCleared: (server: string) => void;
}): React.ReactElement {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<Awaited<ReturnType<typeof readWorkspaceHistory>> | null>(null);
  const [selected, setSelected] = useState("");
  const [fetching, setFetching] = useState(false);
  const [listError, setListError] = useState("");
  const [cleanupError, setCleanupError] = useState("");
  const [confirmation, setConfirmation] = useState<Awaited<ReturnType<typeof previewWorkspaceHistory>> | null>(null);
  const [operation, setOperation] = useState<"preview" | "delete" | null>(null);
  const inFlight = useRef<AbortController | null>(null);
  useEffect(() => () => inFlight.current?.abort(), []);
  const workspace = scope?.workspace;
  const server = scope?.server;
  useEffect(() => {
    if (!workspace || !server) return;
    const controller = new AbortController();
    setFetching(true);
    setListError("");
    void readWorkspaceHistory({ workspace, server }, page, controller.signal).then(value => {
      if (!controller.signal.aborted) setResult(value);
    }).catch(reason => {
      if (!controller.signal.aborted) { setResult(null); setListError(String(reason.message || reason)); }
    }).finally(() => {
      if (!controller.signal.aborted) setFetching(false);
    });
    return () => controller.abort();
  }, [workspace, server, page, revision]);

  const jobs = [...new Map([...(page === 1 ? submitted : []), ...(result?.jobs ?? [])]
    .map(job => [job.job_id, job])).values()];
  const job = jobs.find(item => item.job_id === selected) ?? jobs.find(item => item.job_id === submitted[0]?.job_id) ?? jobs[0];
  const begin = async (action: "preview" | "delete"): Promise<void> => {
    if (!scope || inFlight.current || (action === "delete" && !confirmation)) return;
    const controller = new AbortController();
    inFlight.current = controller;
    setOperation(action);
    setCleanupError("");
    try {
      if (action === "preview") {
        const value = await previewWorkspaceHistory(scope, controller.signal);
        if (controller.signal.aborted) return;
        if (value.active_supplemental) setCleanupError(t("workspaceHistory.activeSupplemental"));
        else if (!value.job_count) setCleanupError(t("workspaceHistory.noneToClear"));
        else setConfirmation(value);
      } else if (confirmation) {
        const receipt = await deleteWorkspaceHistory(scope, confirmation);
        notify({
          type: receipt.failed_files ? "warning" : "success",
          message: t("workspaceHistory.deleted", { count: receipt.deleted_jobs }),
          description: receipt.failed_files ? t("quota.failedFiles", { count: receipt.failed_files }) : undefined,
        });
        onCleared(scope.server);
        if (controller.signal.aborted) return;
        setConfirmation(null);
        setSelected("");
        setResult(null);
        setPage(1);
        setRevision(value => value + 1);
      }
    } catch (reason) {
      if (!controller.signal.aborted) {
        setConfirmation(null);
        setCleanupError((reason as { status?: number } | null)?.status === 409 ?
          t("workspaceHistory.changed") : String((reason as Error).message || reason));
      }
    } finally {
      inFlight.current = null;
      if (!controller.signal.aborted) setOperation(null);
    }
  };

  return <>
    <div className="tr-history-toolbar">
      {jobs.length ? <Select aria-label={t("workspaceHistory.job")} value={job?.job_id}
        options={jobs.map(item => ({ value: item.job_id, label: item.task_name || item.job_id }))}
        onChange={setSelected} /> : null}
      {scope ? <Space wrap size={6}>
        {page > 1 || result?.hasMore ? <>
          <Button size="small" disabled={fetching || page === 1} onClick={() => setPage(value => value - 1)}>{t("pagination.previous")}</Button>
          <Button size="small" disabled={fetching || !result?.hasMore} onClick={() => setPage(value => value + 1)}>{t("pagination.next")}</Button>
        </> : null}
        <Button size="small" type="text" aria-label={t("workspaceHistory.refresh")} icon={<ReloadOutlined />}
          disabled={fetching || operation !== null} onClick={() => setRevision(value => value + 1)} />
        {jobs.length ? <Button size="small" danger loading={operation === "preview"}
          disabled={operation !== null || fetching} onClick={() => void begin("preview")}>{t("workspaceHistory.clear")}</Button> : null}
      </Space> : null}
    </div>
    {listError ? <Alert type="error" showIcon message={listError} /> : null}
    {cleanupError ? <Alert type="warning" showIcon message={cleanupError} /> : null}
    {job ? <JobDetail key={jobURL(job)} job={job} /> : fetching ? <Spin /> : <Empty description={t("workspaceHistory.empty")} />}
    <Modal centered open={confirmation !== null} title={t("workspaceHistory.confirm")} closable={operation !== "delete"}
      maskClosable={operation !== "delete"} keyboard={operation !== "delete"} cancelButtonProps={{ disabled: operation === "delete" }}
      onCancel={() => setConfirmation(null)} onOk={() => void begin("delete")} confirmLoading={operation === "delete"}
      okText={t("quota.delete")} okButtonProps={{ danger: true }} cancelText={t("configuration.cancel")}>
      {confirmation ? <p>{t("workspaceHistory.confirmDetails", { count: confirmation.job_count, server })}</p> : null}
    </Modal>
  </>;
}
