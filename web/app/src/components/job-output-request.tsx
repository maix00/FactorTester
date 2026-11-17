import React, { useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Empty, Modal, Space, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { request } from "../configuration/api.ts";
import { jobURL, supplementalJobPageArgs, type JobReference } from "../job-model.ts";
import { usePageInstance } from "../page-instance.ts";

type OutputChoice = { name: string; label: string; label_en?: string; analyses: string[]; after_run: boolean };

export function JobOutputRequest({ job }: { job: JobReference }): React.ReactElement {
  const { t, i18n } = useTranslation();
  const { open: openPage } = usePageInstance();
  const [open, setOpen] = useState(false);
  const [choices, setChoices] = useState<OutputChoice[] | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState<{ job?: JobReference & { port?: number } } | null>(null);
  const submission = useRef<AbortController | null>(null);
  useEffect(() => () => submission.current?.abort(), []);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    void request("/api/jobs/artifact-capabilities", { signal: controller.signal })
      .then(payload => {
        if (controller.signal.aborted) return;
        if (!Array.isArray(payload.outputs)) throw new Error(t("jobOutputs.unavailable"));
        setChoices(payload.outputs.filter((item: OutputChoice) =>
          item?.after_run === true && typeof item.name === "string" &&
          typeof item.label === "string" && Array.isArray(item.analyses) && item.analyses.includes("ic"),
        ));
      })
      .catch(reason => {
        if (!controller.signal.aborted) setError(String(reason.message || reason));
      });
    return () => controller.abort();
  }, [open, t]);

  const show = (): void => {
    setChoices(null);
    setSelected([]);
    setError("");
    setOpen(true);
  };
  const submit = async (): Promise<void> => {
    if (!selected.length || submission.current) return;
    const controller = new AbortController();
    submission.current = controller;
    setSubmitting(true);
    setError("");
    try {
      const payload = await request(jobURL(job, "/supplementals"), {
        method: "POST",
        body: JSON.stringify({ kind: "report_output_generation", params: { output_requests: selected } }),
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      const jobID = payload.job?.job_id;
      if (typeof jobID !== "string" && payload.cached !== true) throw new Error(t("jobOutputs.unavailable"));
      setReceipt({ job: jobID ? payload.job : undefined });
      setOpen(false);
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      submission.current = null;
      if (!controller.signal.aborted) setSubmitting(false);
    }
  };

  const submittedJob = receipt?.job;
  return <Space wrap className="tr-job-output-actions">
    <Button onClick={show}>{t("jobOutputs.generate")}</Button>
    {receipt ? <span role="status">{t(receipt.job ? "jobOutputs.queued" : "jobOutputs.ready")}</span> : null}
    {submittedJob ? <Button type="link" onClick={() => openPage("job-detail", supplementalJobPageArgs(job, submittedJob))}>{t("jobOutputs.openJob")}</Button> : null}
    <Modal open={open} title={t("jobOutputs.generate")} okText={t("jobOutputs.submit")}
      cancelText={t("configuration.cancel")} onCancel={() => setOpen(false)}
      closable={!submitting} keyboard={!submitting} maskClosable={!submitting}
      cancelButtonProps={{ disabled: submitting }} okButtonProps={{ disabled: !selected.length }}
      confirmLoading={submitting} onOk={() => void submit()}>
      {error ? <Alert type="error" showIcon message={error} /> : null}
      {choices?.length ? <Checkbox.Group className="tr-job-output-choices" value={selected}
        disabled={submitting} onChange={setSelected}
        options={choices.map(choice => ({
          value: choice.name,
          label: i18n.language.startsWith("en") ? choice.label_en || choice.label : choice.label,
        }))} /> : choices ? <Empty description={t("empty")} /> : !error ? <Spin /> : null}
    </Modal>
  </Space>;
}
