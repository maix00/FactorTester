import { loadScript } from "../assets.ts";
import { mountFactorChart } from "./workbench/factor-chart.tsx";
import { mountPriceChart } from "./workbench/price-chart.tsx";
import type { MarketBar } from "./market-data.ts";
export type { PriceMarker, PriceSignal } from "./workbench/price-chart.tsx";
export type { MarketBar } from "./market-data.ts";
export type RangeBand = { id: string; label: string; start: number; end: number };
export type PriceHandle = ReturnType<typeof mountPriceChart>;
export type Indicator = { id: string; label: string; points: { timestamp: number; value: number | null }[] };
let ready: Promise<void> | undefined;
export function loadChartRuntime(): Promise<void> {
  if (!ready) ready = (async () => {
    if (!(window as Window & { LightweightCharts?: unknown }).LightweightCharts) await loadScript("/app-static/vendor/lightweight-charts/lightweight-charts.standalone.production.js");
    if (!(window as Window & { LightweightCharts?: unknown }).LightweightCharts) throw new Error("Chart renderer unavailable");
  })().catch((reason) => { ready = undefined; throw reason; });
  return ready;
}

export { mountFactorChart, mountPriceChart };
