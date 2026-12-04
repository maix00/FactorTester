import React, { useMemo, useState } from "react";
import { Alert, Button, Select } from "antd";
import { useTranslation } from "react-i18next";
import { TRDataTable } from "../components/data-table.tsx";
import type { JobReference } from "../job-model.ts";
import { useArtifactProjection } from "./use-artifact-projection.ts";

type TableRow = Record<string, unknown>;
type DisplayRow = { record: TableRow; index: number };
type TableProjection = {
  columns: string[]; rows: TableRow[]; page: number; page_size: number; total: number;
};

export function HistoricalBacktestTables({ job, options }: {
  job: JobReference;
  options: { value: string; label: string }[];
}): React.ReactElement {
  const { t } = useTranslation();
  const [choice, setChoice] = useState(options[0].value);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(20);
  const artifact = options.find(option => option.value === choice)?.value ?? options[0].value;
  const { current, previous, retry } = useArtifactProjection<TableProjection>(job, artifact, {
    mode: "table", page, page_size: size,
  });
  const data = current?.data ?? previous;
  const offset = data ? (data.page - 1) * data.page_size : 0;
  const rows = useMemo(() => (data?.rows ?? []).map((record, index) => ({ record, index: offset + index })), [data, offset]);

  return <section className="tr-historical-equity">
    {options.length > 1 ? <div className="tr-historical-equity-controls">
      <Select aria-label={t("historicalEquity.details")} value={artifact} onChange={value => {
        setChoice(value);
        setPage(1);
      }} options={options} />
    </div> : <h3 className="tr-historical-table-title">{options[0].label}</h3>}
    {current?.error ? <Alert type="error" showIcon message={t("loadFailed")} description={current.error}
      action={<Button size="small" onClick={retry}>{t("retry")}</Button>} />
      : <TRDataTable<DisplayRow> rows={rows} rowKey="index" loading={!current}
        columns={(data?.columns ?? []).map(key => ({
          title: t(`historicalEquity.columns.${key}`, { defaultValue: key }),
          align: rows.some(row => typeof row.record[key] === "number") ? "right" : "left",
          key, render: (_, row) => cell(key, row.record[key]),
        }))}
        pagination={{ page: current?.data?.page ?? page, pageSize: size, total: data?.total ?? 0,
          hideOnSinglePage: true, onChange: (next, pageSize) => {
            setPage(pageSize === size ? next : 1);
            setSize(pageSize);
          } }}
      />}
  </section>;
}

function cell(key: string, value: unknown): string {
  if (value == null) return "—";
  if (key === "timestamp" && typeof value === "string") return value.replace(/^(\d{4}-\d{2}-\d{2})T/, "$1 ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
