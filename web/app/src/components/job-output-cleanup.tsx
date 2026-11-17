import React, { useEffect, useRef, useState } from "react";
import { DeleteOutlined } from "@ant-design/icons";
import { Alert, Button, Modal } from "antd";
import { useTranslation } from "react-i18next";
import { request } from "../configuration/api.ts";
import { notify } from "../notifications/core.ts";
import { deleteJobOutputs, jobCleanupPreview, type JobCleanupPreview } from "../quota-cleanup.ts";
import { formatQuotaBytes } from "../quota-model.ts";

type Confirmation = { preview: JobCleanupPreview; artifactName?: string };
type CleanupProps = {
  jobId: string;
  serverId: string;
  refresh: () => void;
  children: (remove?: (name: string) => React.ReactNode) => React.ReactNode;
};

export function JobOutputCleanup({ jobId, serverId, refresh, children }: CleanupProps): React.ReactElement {
  const { t } = useTranslation();
  const [confirmation, setConfirmation] = useState<Confirmation | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState("");
  const requestRef = useRef<AbortController | null>(null);
  useEffect(() => () => requestRef.current?.abort(), []);

  const prepare = async (artifactName?: string): Promise<void> => {
    if (requestRef.current) return;
    const controller = new AbortController();
    requestRef.current = controller;
    setPending(artifactName ?? "");
    setError("");
    try {
      const preview = await jobCleanupPreview(serverId, jobId, request, { artifactName, signal: controller.signal });
      if (!controller.signal.aborted) setConfirmation({ preview, artifactName });
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      requestRef.current = null;
      if (!controller.signal.aborted) setPending(null);
    }
  };

  const remove = async (): Promise<void> => {
    if (!confirmation || requestRef.current) return;
    const controller = new AbortController();
    requestRef.current = controller;
    setDeleting(true);
    try {
      const result = await deleteJobOutputs(serverId, jobId, confirmation.preview, request, confirmation.artifactName);
      if (result.success !== true || result.deleted_artifacts !== confirmation.preview.artifact_count) {
        throw new Error(t("jobOutputs.cleanupChanged"));
      }
      notify({
        type: result.failed_files ? "warning" : "success",
        message: t("quota.cleanupResult", { deleted: result.deleted_artifacts, queued: 0 }),
        description: result.failed_files ? t("quota.failedFiles", { count: result.failed_files }) : undefined,
      });
      if (!controller.signal.aborted) refresh();
    } catch (reason) {
      if (!controller.signal.aborted) setError(
        (reason as { status?: number } | null)?.status === 409 ? t("jobOutputs.cleanupChanged")
          : reason instanceof Error ? reason.message : String(reason),
      );
    } finally {
      requestRef.current = null;
      if (!controller.signal.aborted) {
        setDeleting(false);
        setConfirmation(null);
      }
    }
  };

  return <>
    <div className="tr-job-cleanup-bar">
      <Button size="small" danger loading={pending === ""} disabled={pending !== null || deleting}
        onClick={() => void prepare()}>{t("quota.deleteJob")}</Button>
    </div>
    {error ? <Alert className="tr-job-cleanup-error" showIcon type="error" message={t("jobOutputs.cleanupFailed")} description={error} /> : null}
    {children(name => <Button size="small" type="text" danger icon={<DeleteOutlined />}
      title={t("jobOutputs.remove")} aria-label={`${t("jobOutputs.remove")} · ${name}`}
      loading={pending === name} disabled={pending !== null || deleting} onClick={() => void prepare(name)} />)}
    <Modal centered open={confirmation !== null}
      title={t(confirmation?.artifactName ? "jobOutputs.confirmRemove" : "quota.confirmJob")}
      okText={t("quota.delete")} okButtonProps={{ danger: true }} confirmLoading={deleting}
      cancelText={t("configuration.cancel")} cancelButtonProps={{ disabled: deleting }}
      closable={!deleting} keyboard={!deleting} maskClosable={!deleting}
      onCancel={() => { if (!deleting) setConfirmation(null); }} onOk={() => void remove()}>
      {confirmation?.artifactName ? <strong className="tr-job-file-name">{confirmation.artifactName}</strong> : null}
      {confirmation ? <p>{t("quota.confirmJobDetails", {
        count: confirmation.preview.artifact_count, bytes: formatQuotaBytes(confirmation.preview.bytes),
      })}</p> : null}
    </Modal>
  </>;
}
