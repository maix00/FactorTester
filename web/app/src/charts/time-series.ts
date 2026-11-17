import { timestampOf } from "./market-data.ts";

export type TimeSeriesPoint = { time: number; value?: number };

export function timeSeriesPoints(timestamps: unknown[], values: unknown[]): TimeSeriesPoint[] {
  const points = new Map<number, number | undefined>();
  for (let index = 0; index < values.length; index++) {
    const stamp = timestamps[index];
    if ((typeof stamp !== "string" || !stamp.trim()) && typeof stamp !== "number") continue;
    const time = Math.floor(timestampOf(stamp) / 1000);
    if (!Number.isFinite(time)) continue;
    const candidate = values[index];
    points.set(time, typeof candidate === "number" && Number.isFinite(candidate) ? candidate : undefined);
  }
  return [...points.entries()].sort((a, b) => a[0] - b[0])
    .map(([time, value]) => value === undefined ? { time } : { time, value });
}
