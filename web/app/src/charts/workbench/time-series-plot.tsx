import React, { useEffect, useRef, useState } from "react";
import { Alert } from "antd";
import { loadChartRuntime } from "../runtime.ts";
import type { TimeSeriesPoint } from "../time-series.ts";

type LineLibrary = {
  LineSeries: unknown;
  createChart: (element: HTMLElement, options: object) => {
    addSeries: (type: unknown, options: object) => { setData: (points: TimeSeriesPoint[]) => void };
    timeScale: () => { fitContent: () => void };
    remove: () => void;
  };
};

export function TimeSeriesPlot({ label, points, formatValue }: {
  label: string;
  points: TimeSeriesPoint[];
  formatValue?: (value: number) => string;
}): React.ReactElement {
  const host = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let cleanup: (() => void) | undefined;
    setError("");
    void loadChartRuntime().then(() => {
      if (!active || !host.current) return;
      const api = (window as unknown as { LightweightCharts: LineLibrary }).LightweightCharts;
      const styles = getComputedStyle(host.current);
      const chart = api.createChart(host.current, {
        autoSize: true,
        layout: {
          background: { color: styles.getPropertyValue("--panel").trim() },
          textColor: styles.getPropertyValue("--text").trim(),
        },
        timeScale: { timeVisible: true, secondsVisible: false, minBarSpacing: 0.05 },
        rightPriceScale: { borderVisible: false },
        localization: formatValue ? { priceFormatter: formatValue } : undefined,
      });
      cleanup = () => chart.remove();
      const line = chart.addSeries(api.LineSeries, {
        color: styles.getPropertyValue("--accent").trim(),
        lineWidth: 2,
        ...(formatValue ? { priceFormat: { type: "custom", formatter: formatValue, minMove: 0.0001 } } : {}),
      });
      line.setData(points);
      chart.timeScale().fitContent();
    }).catch(reason => { if (active) setError(String(reason.message || reason)); });
    return () => { active = false; cleanup?.(); };
  }, [points, formatValue]);

  return <>
    {error ? <Alert type="error" message={error} /> : null}
    <div className="tr-time-series-chart" ref={host} role="img" aria-label={label} />
  </>;
}
