import { timeSeriesPoints } from "../charts/time-series.ts";

export type EquityMetric = "values" | "drawdown" | "max_drawdown";

export function historicalEquityArtifact(names: string[]): string | undefined {
  return ["equity_curve_data", "equity_curve_data.json"].find(name => names.includes(name));
}

export function historicalEquitySeries(value: unknown, metric: EquityMetric) {
  const series = (value as { series?: unknown[] } | null)?.series;
  if (!Array.isArray(series)) return [];
  return series.flatMap((item, index) => {
    const row = item as Partial<Record<EquityMetric | "label" | "timestamps" | "currency", unknown>> | null;
    const values = row?.[metric];
    if (!Array.isArray(row?.timestamps) || !Array.isArray(values) || values.length !== row.timestamps.length) return [];
    const points = timeSeriesPoints(row.timestamps, values);
    if (!points.some(point => point.value !== undefined)) return [];
    return [{
      index, points,
      label: typeof row.label === "string" ? row.label : "",
      currency: typeof row.currency === "string" && /^[A-Z]{3}$/.test(row.currency) ? row.currency : undefined,
    }];
  });
}
