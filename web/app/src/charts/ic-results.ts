import { timestampOf } from "./market-data.ts";

export type ICProjection = { key: string; label: string; order: number; sources: string[] };
export type ICPoint = { time: number; value?: number };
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

export function icTimePoints(series: ICSeries): ICPoint[] {
  const points = new Map<number, number | undefined>();
  for (let index = 0; index < series.values.length; index++) {
    const stamp = series.timestamps[index];
    if ((typeof stamp !== "string" || !stamp.trim()) && typeof stamp !== "number") continue;
    const time = Math.floor(timestampOf(stamp) / 1000);
    if (!Number.isFinite(time)) continue;
    const candidate = series.values[index];
    points.set(time, typeof candidate === "number" && Number.isFinite(candidate) ? candidate : undefined);
  }
  return [...points.entries()].sort((a, b) => a[0] - b[0])
    .map(([time, value]) => value === undefined ? { time } : { time, value });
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
