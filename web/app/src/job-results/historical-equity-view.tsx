import React, { useEffect, useMemo, useState } from "react";
import { Alert, Button, DatePicker, Empty, Select, Segmented, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { TimeSeriesPlot } from "../charts/workbench/time-series-plot.tsx";
import { request } from "../configuration/api.ts";
import { jobURL, type JobReference } from "../job-model.ts";
import { historicalEquitySeries, type EquityMetric } from "./historical-equity.ts";
import "./historical-equity.css";

type Projection = {
  series: unknown[];
  sampling?: { returned_points: number; visible_points: number };
};

export function HistoricalEquityView({ job, artifact }: { job: JobReference; artifact: string }): React.ReactElement {
  const { t, i18n } = useTranslation();
  const [metric, setMetric] = useState<EquityMetric>("values");
  const [selected, setSelected] = useState(0);
  const [range, setRange] = useState<{ from?: number; to?: number }>({});
  const [retry, setRetry] = useState(0);
  const [response, setResponse] = useState<{ key: string; data?: Projection; error?: string }>();
  const url = jobURL(job, `/artifacts/${encodeURIComponent(artifact)}/query`);
  const body = JSON.stringify({ mode: "series", max_points: 1200, sample_by: metric, ...range });
  const key = JSON.stringify([url, body, retry]);
  useEffect(() => {
    const controller = new AbortController();
    void request(url, { method: "POST", body, signal: controller.signal }).then(value => {
      if (!controller.signal.aborted) setResponse({ key, data: value.data });
    }).catch(reason => {
      if (!controller.signal.aborted) setResponse({ key, error: String(reason.message || reason) });
    });
    return () => controller.abort();
  }, [url, body, key]);
  const current = response?.key === key ? response : undefined;
  const data = current?.data;
  const series = useMemo(() => historicalEquitySeries(data, metric), [data, metric]);
  const visible = series.find(item => item.index === selected) ?? series[0];
  const currency = visible?.currency;
  const formatValue = useMemo(() => {
    const options: Intl.NumberFormatOptions = metric !== "values"
      ? { style: "percent", maximumFractionDigits: 2 }
      : currency ? { style: "currency", currency, maximumFractionDigits: 2 } : { maximumFractionDigits: 2 };
    return new Intl.NumberFormat(i18n.language, options).format;
  }, [currency, i18n.language, metric]);
  const sampling = data?.sampling;

  return <section className="tr-historical-equity" aria-label={t("historicalEquity.title")}>
    <div className="tr-historical-equity-controls">
      <Segmented<EquityMetric> aria-label={t("historicalEquity.title")} value={metric} onChange={setMetric}
        options={(["values", "drawdown", "max_drawdown"] as const).map(value => ({ value, label: t(`historicalEquity.${value}`) }))} />
      {series.length > 1 ? <Select aria-label={t("icResults.seriesChoice")} value={visible.index} onChange={setSelected}
        options={series.map(item => ({ value: item.index, label: item.label || t("historicalEquity.series", { number: item.index + 1 }) }))} /> : null}
      <DatePicker.RangePicker placeholder={[t("historicalEquity.from"), t("historicalEquity.to")]} onChange={dates => {
        if (!dates?.[0] || !dates[1]) { setRange({}); return; }
        const from = Date.parse(`${dates[0].format("YYYY-MM-DD")}T00:00:00.000Z`);
        const to = Date.parse(`${dates[1].format("YYYY-MM-DD")}T23:59:59.999Z`);
        setRange({ from, to });
      }} />
    </div>
    {current?.error ? <Alert type="error" showIcon message={t("historicalEquity.failed")} description={current.error}
      action={<Button size="small" onClick={() => setRetry(value => value + 1)}>{t("retry")}</Button>} />
      : !current ? <div className="tr-historical-equity-pending"><Spin /></div>
      : visible ? <TimeSeriesPlot label={visible.label ? `${t(`historicalEquity.${metric}`)} · ${visible.label}` : t(`historicalEquity.${metric}`)}
        points={visible.points} formatValue={formatValue} />
      : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("empty")} />}
    {sampling && sampling.returned_points < sampling.visible_points
      ? <div className="tr-historical-equity-sampling">{t("historicalEquity.sampled", {
        shown: sampling.returned_points, total: sampling.visible_points,
      })}</div> : null}
  </section>;
}
