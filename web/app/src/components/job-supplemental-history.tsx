import React, { useEffect, useState } from "react";
import { Alert, Button, Tag } from "antd";
import { useTranslation } from "react-i18next";
import { request } from "../configuration/api.ts";
import { formatDate } from "../format.ts";
import { jobURL, supplementalJobPageArgs, type JobReference } from "../job-model.ts";
import { usePageInstance } from "../page-instance.ts";
import { TRDataTable } from "./data-table.tsx";

type SupplementalJob = JobReference & {
  supplemental_kind?: string;
  updated_at?: number;
  port?: number;
  target?: { outputs?: { label: string; label_en?: string }[] };
};

export function JobSupplementalHistory({ job, revision }: {
  job: JobReference; revision: number;
}): React.ReactElement {
  const { t, i18n } = useTranslation();
  const { open, active } = usePageInstance();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [listing, setListing] = useState<{ jobs: SupplementalJob[]; total: number } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const url = jobURL(job, "/supplementals");

  useEffect(() => {
    if (active === false) return;
    const controller = new AbortController();
    const query = new URLSearchParams({ page: String(page), limit: String(pageSize) });
    setLoading(true);
    setError("");
    void request(`${url}${url.includes("?") ? "&" : "?"}${query}`, { signal: controller.signal })
      .then(payload => {
        if (controller.signal.aborted) return;
        if (!Array.isArray(payload.jobs) || payload.jobs.some((item: SupplementalJob | null) => typeof item?.job_id !== "string" || !item.job_id) ||
          !Number.isSafeInteger(payload.total) || payload.total < 0) {
          throw new Error(t("jobOutputs.unavailable"));
        }
        setListing({ jobs: payload.jobs, total: payload.total });
      })
      .catch(reason => {
        if (!controller.signal.aborted) setError(String(reason.message || reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [active, page, pageSize, reload, revision, t, url]);

  const refresh = <Button size="small" disabled={loading} onClick={() => setReload(value => value + 1)}>{t("configuration.reload")}</Button>;
  if (error) return <Alert type="error" showIcon message={t("loadFailed")} description={error} action={refresh} />;
  return <>
    {refresh}
    <TRDataTable<SupplementalJob> rows={listing?.jobs ?? []} loading={loading} rowKey="job_id"
      pagination={{ page, pageSize, total: listing?.total ?? 0, hideOnSinglePage: true,
        onChange: (nextPage, nextSize) => { setPage(nextSize === pageSize ? nextPage : 1); setPageSize(nextSize); },
      }} columns={[
        { title: t("jobs.task"), key: "task", render: (_, item) => {
          const labels = (item.target?.outputs || []).map(output =>
            i18n.language.startsWith("en") ? (output.label_en || output.label) : output.label,
          ).join(" · ");
          return <button className="tr-table-link tr-supplemental-job-link" type="button" title={item.job_id} onClick={() => open("job-detail", supplementalJobPageArgs(job, item))}>
            {labels || item.task_name || t(`jobOutputs.kind.${item.supplemental_kind}`, { defaultValue: item.supplemental_kind || item.job_id })}
          </button>;
        } },
        { title: t("jobs.status"), key: "status", render: (_, item) =>
          <Tag>{t(`jobs.states.${item.status}`, { defaultValue: item.status || "—" })}</Tag> },
        { title: t("jobs.updated"), key: "updatedAt", render: (_, item) =>
          item.updated_at ? formatDate(item.updated_at, { dateStyle: "short", timeStyle: "short" }) : "—" },
      ]} />
  </>;
}
