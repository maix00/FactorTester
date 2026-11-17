import React, { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Empty, Select } from "antd";
import { useTranslation } from "react-i18next";
import { icHistogram, icSeries, icTimePoints, type ICPoint } from "../charts/ic-results.ts";
import { loadChartRuntime } from "../charts/runtime.ts";

type LineLibrary = {
  LineSeries: unknown;
  createChart: (element: HTMLElement, options: object) => {
    addSeries: (type: unknown, options: object) => { setData: (points: ICPoint[]) => void };
    timeScale: () => { fitContent: () => void };
    remove: () => void;
  };
};

export function ICSeriesView({ artifact, distribution }: { artifact: unknown; distribution: boolean }): React.ReactElement {
  const { t } = useTranslation();
  const series = useMemo(() => icSeries(artifact), [artifact]);
  const [selected, setSelected] = useState(0);
  const item = series[selected] ?? series[0];
  const host = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (distribution || !item) return;
    let active = true;
    let cleanup: (() => void) | undefined;
    setError("");
    void loadChartRuntime().then(() => {
      if (!active || !host.current) return;
      const api = (window as unknown as { LightweightCharts: LineLibrary }).LightweightCharts;
      const styles = getComputedStyle(host.current);
      const chart = api.createChart(host.current, {
        autoSize: true,
        layout: { background: { color: styles.getPropertyValue("--panel").trim() }, textColor: styles.getPropertyValue("--text").trim() },
        timeScale: { timeVisible: true, secondsVisible: false },
        rightPriceScale: { borderVisible: false },
      });
      cleanup = () => chart.remove();
      const line = chart.addSeries(api.LineSeries, { color: styles.getPropertyValue("--accent").trim(), lineWidth: 2 });
      line.setData(icTimePoints(item));
      chart.timeScale().fitContent();
    }).catch(reason => { if (active) setError(String(reason.message || reason)); });
    return () => { active = false; cleanup?.(); };
  }, [distribution, item]);

  if (!item) return <Empty description={t("empty")} />;
  const counts = distribution ? icHistogram(item.values) : [];
  const maximum = Math.max(1, ...counts);
  return <section className="tr-ic-series-result">
    <Select aria-label={t("icResults.seriesChoice")} value={series[selected] ? selected : 0}
      onChange={setSelected} options={series.map((value, index) => ({ value: index, label: value.label }))} />
    {distribution ? <figure>
      <figcaption>{t("icResults.distributionSamples", { count: counts.reduce((sum, total) => sum + total, 0) })}</figcaption>
      <div className="tr-ic-histogram" role="img" aria-label={counts.map((count, i) => `${(-1 + i / 10).toFixed(1)}: ${count}`).join(", ")}>
        {counts.map((count, index) => <span key={index} title={`${(-1 + index / 10).toFixed(1)}–${(-0.9 + index / 10).toFixed(1)}: ${count}`}
          style={{ height: `${count / maximum * 100}%` }} />)}
      </div>
      <div className="tr-ic-histogram-axis" aria-hidden="true"><span>−1</span><span>0</span><span>1</span></div>
    </figure> : <>
      {error ? <Alert type="error" message={error} /> : null}
      <div className="tr-ic-chart" ref={host} role="img" aria-label={item.label} />
    </>}
  </section>;
}
