import { readJobArtifact, streamJobArtifact } from "../artifacts.ts";
import type { JobReference } from "../job-model.ts";
import type { MarketBar } from "../charts/market-data.ts";
import { csvRows, ledgerTimestamp, openExecutionLedger } from "./execution-ledger.ts";

export const MARKET_BARS_MANIFEST = "market_bars_manifest.json";
export type ReplayMarketSeries = {
  artifact: string; instrument_id: string; count: number; bar_type: string;
  bundle_id: string; bundle_version: string; member_id: string; source_manager_id: string; source_node_id: string;
};
export type FrozenReplayBar = MarketBar & { availableNs: string };

export function replayMarketSeries(value: unknown, files: string[], expectedHash?: string): ReplayMarketSeries[] {
  const record = value as { schema_version?: number; clock?: string; timestamp_unit?: string;
    market_inputs_sha256?: string; series?: ReplayMarketSeries[] } | null;
  if (record?.schema_version !== 1 || record.clock !== "ts_init" || record.timestamp_unit !== "ns" ||
      !Array.isArray(record.series) || !/^[a-f0-9]{64}$/.test(record.market_inputs_sha256 ?? "") ||
      (expectedHash && expectedHash !== record.market_inputs_sha256)) throw new Error("replay_market_manifest_invalid");
  const seen = new Set<string>();
  return record.series.filter(item => {
    if (!item || typeof item.instrument_id !== "string" || !item.instrument_id ||
        !/^market_bars-\d{4,}\.csv\.gz$/.test(item.artifact) ||
        seen.has(item.artifact) || !Number.isSafeInteger(item.count) || item.count < 1) {
      throw new Error("replay_market_manifest_invalid");
    }
    seen.add(item.artifact);
    return files.includes(item.artifact);
  });
}

export async function loadReplayMarketSeries(job: JobReference, files: string[], signal: AbortSignal,
  expectedHash?: string): Promise<ReplayMarketSeries[]> {
  const blob = await readJobArtifact(job, MARKET_BARS_MANIFEST, signal, 1024 * 1024);
  return replayMarketSeries(JSON.parse(await blob.text()), files, expectedHash);
}

const CSV_HEADER = "ts_init,ts_event,open,high,low,close,volume";

export async function* readReplayBars(source: ReadableStream<Uint8Array<ArrayBuffer>>, count: number): AsyncGenerator<FrozenReplayBar> {
  let header = false, seen = 0, previous = -1;
  for await (const row of csvRows(source)) {
    if (!header) {
      if (row.join(",") !== CSV_HEADER) throw new Error("replay_market_columns_invalid");
      header = true;
      continue;
    }
    if (row.length !== 7 || !/^\d+$/.test(row[0]) || !/^\d+$/.test(row[1]) || row.slice(2).some(cell => !cell)) {
      throw new Error("replay_market_bar_invalid");
    }
    const timestamp = Number(BigInt(row[0]) / 1_000_000n);
    const [open, high, low, close, volume] = row.slice(2).map(Number);
    if (!Number.isSafeInteger(timestamp) || timestamp <= previous ||
        ![open, high, low, close, volume].every(Number.isFinite) || ++seen > count) throw new Error("replay_market_bar_invalid");
    previous = timestamp;
    yield { availableNs: row[0], timestamp, open, high, low, close, volume, openInterest: null };
  }
  if (!header || seen !== count) throw new Error("replay_market_count_mismatch");
}

export async function* openReplayBars(job: JobReference, series: ReplayMarketSeries, signal: AbortSignal): AsyncGenerator<FrozenReplayBar> {
  const source = await streamJobArtifact(job, series.artifact, signal);
  yield* readReplayBars(source.pipeThrough(new DecompressionStream("gzip")), series.count);
}

export function fillTimeKey(value?: string): string {
  if (!value) return "";
  if (/^\d+$/.test(value)) return value;
  const utc = ledgerTimestamp(value);
  const milliseconds = Date.parse(utc);
  if (!Number.isFinite(milliseconds)) return "";
  const fraction = /\.(\d+)Z$/.exec(utc)?.[1] ?? "";
  return (BigInt(Math.floor(milliseconds / 1000)) * 1_000_000_000n +
    BigInt(fraction.slice(0, 9).padEnd(9, "0"))).toString();
}

export async function replayFillMarkers(job: JobReference, file: string, series: ReplayMarketSeries,
  bars: FrozenReplayBar[], signal: AbortSignal): Promise<{ timestamp: number; buy: number; sell: number }[]> {
  const nodes = new Map(bars.map(bar => [bar.availableNs, { timestamp: bar.timestamp, buy: 0, sell: 0 }]));
  for await (const fill of openExecutionLedger(job, file, "fills", { query: "", instrument: series.instrument_id }, signal)) {
    const node = nodes.get(fillTimeKey(fill.timestamp));
    if (node && fill.side === "BUY") node.buy++;
    if (node && fill.side === "SELL") node.sell++;
  }
  return [...nodes.values()].filter(node => node.buy || node.sell);
}
