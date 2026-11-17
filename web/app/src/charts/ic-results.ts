import { timeSeriesPoints, type TimeSeriesPoint } from "./time-series.ts";

export type ICProjection = { key: string; label: string; order: number; sources: string[] };
export type ICSeries = { label: string; timestamps: unknown[]; values: unknown[] };

export function retainedICProjections(declarations: unknown, names: string[]): ICProjection[] {
  if (!Array.isArray(declarations)) return [];
  const retained = new Set(names);
  const projections = new Map<string, ICProjection>();
  for (const declaration of declarations) {
    if (!Array.isArray(declaration?.result_tabs)) continue;
    for (const tab of declaration.result_tabs) {
      if (typeof tab?.key !== "string" || typeof tab.label !== "string" || !Array.isArray(tab.source_artifacts)) continue;
      const sources = tab.source_artifacts.filter((name: string) => retained.has(name));
      if (sources.length && !projections.has(tab.key)) {
        projections.set(tab.key, { key: tab.key, label: tab.label, sources, order: Number(tab.order) || 0 });
      }
    }
  }
  return [...projections.values()].sort((a, b) => a.order - b.order);
}

export function icSeries(value: unknown): ICSeries[] {
  const series = (value as { series?: unknown[] } | null)?.series;
  if (!Array.isArray(series)) return [];
  return series.filter((item): item is ICSeries => {
    const row = item as Partial<ICSeries> | null;
    return typeof row?.label === "string" && Array.isArray(row.timestamps) &&
      Array.isArray(row.values) && row.timestamps.length === row.values.length && row.values.length > 0;
  });
}

export function icTimePoints(series: ICSeries): TimeSeriesPoint[] {
  return timeSeriesPoints(series.timestamps, series.values);
}

export function icHistogram(values: unknown[], bins = 20): number[] {
  const counts = Array<number>(bins).fill(0);
  for (const value of values) {
    if (typeof value !== "number" || !Number.isFinite(value) || value < -1 || value > 1) continue;
    const index = Math.min(bins - 1, Math.floor((value + 1) * bins / 2));
    counts[index]++;
  }
  return counts;
}
