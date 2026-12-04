import React, { useEffect, useState } from "react";
import { Alert, Button, Select, Spin, Tabs } from "antd";
import { useTranslation } from "react-i18next";
import { readJobArtifact } from "../artifacts.ts";
import type { ICProjection } from "../charts/ic-results.ts";
import type { JobReference } from "../job-model.ts";
import { ICSeriesView } from "./ic-series-view.tsx";
import { TRDataTable } from "./data-table.tsx";
import { ResultView } from "./result-view.tsx";

type ICRow = Record<string, unknown> & { index: number };

type Loaded = { name: string; data?: unknown; image?: string };

export function ICJobResults({ job, projections, names }: {
  job: JobReference; projections: ICProjection[]; names: string[];
}): React.ReactElement {
  const { t } = useTranslation();
  const [active, setActive] = useState(projections[0].key);
  const [source, setSource] = useState("");
  const [loaded, setLoaded] = useState<Loaded>();
  const [failure, setFailure] = useState<{ name: string; reason: string }>();
  const [retry, setRetry] = useState(0);
  const selected = projections.find(tab => tab.key === active) ?? projections[0];
  const sources = selected.key === "decay" && names.includes("ic_holding_half_life_report")
    ? ["ic_holding_half_life_report", ...selected.sources] : selected.sources;
  const name = sources.includes(source) ? source : sources[0];
  const { job_id, server_id, service_port, execution_node_id } = job;

  useEffect(() => {
    const controller = new AbortController();
    let image: string | undefined;
    setFailure(undefined);
    setLoaded(undefined);
    void readJobArtifact({ job_id, server_id, service_port, execution_node_id }, name, controller.signal, 32 * 1024 * 1024)
      .then(async blob => {
        if (controller.signal.aborted) return;
        if (name === "ic_holding_half_life_report") {
          image = URL.createObjectURL(new Blob([blob], { type: "image/svg+xml" }));
          setLoaded({ name, image });
        } else {
          const data = JSON.parse(await blob.text());
          if (!controller.signal.aborted) setLoaded({ name, data });
        }
      }).catch(reason => {
        if (!controller.signal.aborted) setFailure({ name, reason: String(reason.message || reason) });
      });
    return () => {
      controller.abort();
      if (image) URL.revokeObjectURL(image);
    };
  }, [job_id, server_id, service_port, execution_node_id, name, retry]);

  const payload = loaded?.name === name ? loaded : undefined;
  const failureReason = failure?.name === name ? failure.reason : "";
  const data = payload?.data as { rows?: unknown[] } | null;
  const label = (tab: ICProjection) => t(`icResults.tabs.${tab.key}`, { defaultValue: tab.label });
  const body = <>
    {sources.length > 1 ? <Select aria-label={t("icResults.artifact")} className="tr-ic-artifact-select"
      value={name} onChange={setSource} options={sources.map(value => ({
        value, label: t(`icResults.artifacts.${value}`, { defaultValue: value }),
      }))} /> : null}
    {failureReason ? <Alert type="error" showIcon message={failureReason}
      action={<Button onClick={() => setRetry(value => value + 1)}>{t("retry")}</Button>} />
      : !payload ? <Spin />
      : payload.image ? <img className="tr-ic-report" src={payload.image} alt={label(selected)} />
      : ["series", "distribution"].includes(selected.key) ? <ICSeriesView key={name} artifact={data} distribution={selected.key === "distribution"} />
      : selected.key === "summary" && Array.isArray(data?.rows)
        ? <ICSummary rows={data.rows as Record<string, unknown>[]} />
        : <ResultView value={Array.isArray(data?.rows) ? data.rows : data} />}
  </>;

  return <Tabs className="tr-ic-result-tabs" destroyOnHidden activeKey={selected.key} onChange={key => { setSource(""); setActive(key); }}
    items={projections.map(tab => ({ key: tab.key, label: label(tab), children: tab.key === selected.key ? body : null }))} />;
}

function ICSummary({ rows }: { rows: Record<string, unknown>[] }): React.ReactElement {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [showRaw, setShowRaw] = useState(false);
  const offset = (page - 1) * pageSize;
  const numbers = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 });
  const cell = (value: unknown): string => value == null ? "—" : typeof value === "number"
    ? numbers.format(value) : String(value);

  return <>
    <TRDataTable<ICRow> rows={rows.slice(offset, offset + pageSize).map((row, index) => ({ ...row, index: offset + index }))}
      rowKey="index" pagination={{ page, pageSize, total: rows.length, hideOnSinglePage: true,
        onChange: (next, size) => { setPage(size === pageSize ? next : 1); setPageSize(size); },
      }} columns={[
        { title: t("icResults.factor"), key: "factor", render: (_, row) => cell(row.factor_alias ?? row.factor) },
        { title: t("icResults.horizon"), key: "horizon", render: (_, row) => cell(row.forward_return_horizon ?? row.primary_forward_return_horizon) },
        { title: t("icResults.mean"), key: "mean", render: (_, row) => cell(row.mean_ic ?? row.mean_ic_primary) },
        { title: t("icResults.observations"), key: "observations", render: (_, row) => cell(row.n_signal_observations ?? row.n_signal_observations_primary) },
      ]} />
    <details className="tr-ic-raw" onToggle={event => setShowRaw(event.currentTarget.open)}>
      <summary>{t("icResults.fullStatistics")}</summary>
      {showRaw ? <ResultView value={rows} /> : null}
    </details>
  </>;
}
