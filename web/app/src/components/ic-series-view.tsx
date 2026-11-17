import React, { useMemo, useState } from "react";
import { Empty, Select } from "antd";
import { useTranslation } from "react-i18next";
import { icHistogram, icSeries, icTimePoints } from "../charts/ic-results.ts";
import { TimeSeriesPlot } from "../charts/workbench/time-series-plot.tsx";

export function ICSeriesView({ artifact, distribution }: { artifact: unknown; distribution: boolean }): React.ReactElement {
  const { t } = useTranslation();
  const series = useMemo(() => icSeries(artifact), [artifact]);
  const [selected, setSelected] = useState(0);
  const item = series[selected] ?? series[0];
  const points = useMemo(() => item && !distribution ? icTimePoints(item) : [], [item, distribution]);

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
    </figure> : <TimeSeriesPlot label={item.label} points={points} />}
  </section>;
}
