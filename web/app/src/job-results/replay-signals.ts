import { readJobArtifact, streamJobArtifact } from "../artifacts.ts";
import type { JobReference } from "../job-model.ts";

export const REPLAY_SIGNAL_MANIFEST = "factor_series_manifest.json";
export const REPLAY_SIGNAL_TRACE = "factor_series.jsonl.gz";
const MAX_LINE = 1024 * 1024;
const SECOND_NS = 1_000_000_000n;

type SignalRoute = { instrument: string; available: bigint };
export type SignalChoice = {
  id: string; strategy: string; role: string; product: string; factorRef: string; index: number;
};
export type SignalLayout = {
  width: number; rows: number; choices: SignalChoice[];
  marketHash?: string; routes: Map<string, SignalRoute[]>;
};
export type SignalPoint = { timestamp: number; value: number | null };
export type SignalWindow = { start: bigint; end: bigint; instrument: string };

export function hasReplaySignals(files: string[]): boolean {
  return files.includes(REPLAY_SIGNAL_MANIFEST) && files.includes(REPLAY_SIGNAL_TRACE);
}

export function replaySignalLayout(value: unknown): SignalLayout {
  const data = value as {
    schema_version: number; encoding: string; timestamp_unit: string; layout: string;
    file?: { name?: string }; rows: number; output_count: number; products: string[];
    strategy_outputs: Record<string, { products: string[]; roles: Record<string, { slot: number; factor_ref: string }> }>;
    execution_routes?: { product: string; instrument_id: string; available_at_ns: string }[];
    market_inputs_sha256?: string;
  } | null;
  if (data?.schema_version !== 1 || data.encoding !== "jsonl+gzip" || data.timestamp_unit !== "ns" ||
      data.layout !== "output-major, then product-major" || data.file?.name !== REPLAY_SIGNAL_TRACE ||
      !Number.isSafeInteger(data.rows) || data.rows < 0 || !Number.isSafeInteger(data.output_count) ||
      data.output_count < 1 || !Array.isArray(data.products) || !data.products.length ||
      !data.strategy_outputs || typeof data.strategy_outputs !== "object") throw new Error("replay_signal_manifest_invalid");

  const products = new Map(data.products.map((product, index) => [product, index]));
  if (products.size !== data.products.length || data.products.some(product => typeof product !== "string" || !product) ||
      !Number.isSafeInteger(products.size * data.output_count)) throw new Error("replay_signal_manifest_invalid");

  const choices: SignalChoice[] = [];
  for (const [strategy, binding] of Object.entries(data.strategy_outputs)) {
    if (!Array.isArray(binding?.products) || !binding.roles || typeof binding.roles !== "object") throw new Error("replay_signal_manifest_invalid");
    for (const [role, output] of Object.entries(binding.roles)) {
      if (!Number.isSafeInteger(output?.slot) || output.slot < 0 || output.slot >= data.output_count ||
          typeof output.factor_ref !== "string") throw new Error("replay_signal_manifest_invalid");
      for (const product of binding.products) {
        const offset = products.get(product);
        if (offset === undefined) throw new Error("replay_signal_manifest_invalid");
        choices.push({
          id: JSON.stringify([strategy, role, product]), strategy, role, product,
          factorRef: output.factor_ref, index: output.slot * products.size + offset,
        });
      }
    }
  }
  const routes = new Map<string, SignalRoute[]>();
  if (data.execution_routes !== undefined) {
    if (!Array.isArray(data.execution_routes)) throw new Error("replay_signal_manifest_invalid");
    for (const route of data.execution_routes) {
      if (!route || !products.has(route.product) || typeof route.instrument_id !== "string" ||
          !route.instrument_id || typeof route.available_at_ns !== "string" || !/^\d+$/.test(route.available_at_ns)) {
        throw new Error("replay_signal_manifest_invalid");
      }
      const entry = routes.get(route.product) ?? [];
      entry.push({ instrument: route.instrument_id, available: BigInt(route.available_at_ns) });
      routes.set(route.product, entry);
    }
    for (const entry of routes.values()) {
      entry.sort((a, b) => a.available < b.available ? -1 : a.available > b.available ? 1 : 0);
      if (entry.some((route, index) => index && entry[index - 1].available === route.available)) {
        throw new Error("replay_signal_manifest_invalid");
      }
    }
  }
  const marketHash = typeof data.market_inputs_sha256 === "string" && /^[a-f0-9]{64}$/.test(data.market_inputs_sha256) ?
    data.market_inputs_sha256 : undefined;
  return { width: products.size * data.output_count, rows: data.rows, choices, marketHash, routes };
}

export async function loadReplaySignalLayout(job: JobReference, signal: AbortSignal): Promise<SignalLayout> {
  const blob = await readJobArtifact(job, REPLAY_SIGNAL_MANIFEST, signal, 4 * 1024 * 1024);
  return replaySignalLayout(JSON.parse(await blob.text()));
}

async function* lines(source: ReadableStream<Uint8Array<ArrayBuffer>>): AsyncGenerator<string> {
  const reader = source.pipeThrough(new TextDecoderStream("utf-8", { fatal: true })).getReader();
  let remainder = "", exhausted = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) { exhausted = true; break; }
      const text = remainder + value;
      let offset = 0;
      for (let end = text.indexOf("\n"); end !== -1; end = text.indexOf("\n", offset)) {
        if (end - offset > MAX_LINE) throw new Error("replay_signal_row_too_large");
        if (end > offset) yield text.slice(offset, end);
        offset = end + 1;
      }
      remainder = text.slice(offset);
      if (remainder.length > MAX_LINE) throw new Error("replay_signal_row_too_large");
    }
    if (remainder) yield remainder;
  } finally {
    if (!exhausted) await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

export async function* readReplaySignals(source: ReadableStream<Uint8Array<ArrayBuffer>>, layout: SignalLayout,
  choice: SignalChoice, window?: SignalWindow): AsyncGenerator<SignalPoint> {
  const routes = layout.routes.get(choice.product) ?? [];
  let previous = -1n, seen = 0, route = -1;
  let pending: SignalPoint | undefined;
  for await (const line of lines(source)) {
    // The native wire uses JSON integer tokens. Retain their exact nanoseconds before JSON.parse.
    const token = /(?:^|[{,])\s*"available_at_ns"\s*:\s*(\d+)\s*(?=[,}])/.exec(line)?.[1];
    if (token === undefined) throw new Error("replay_signal_clock_invalid");
    const available = BigInt(token);
    if (available < previous || ++seen > layout.rows) throw new Error("replay_signal_clock_invalid");
    previous = available;
    if (window && available < window.start) continue;
    if (window && available > window.end) {
      if (pending) yield pending;
      return;
    }
    const row = JSON.parse(line) as { values?: unknown[]; freshness?: unknown[] } | null;
    if (!Array.isArray(row?.values) || !Array.isArray(row.freshness) ||
        row.values.length !== layout.width || row.freshness.length !== layout.width) throw new Error("replay_signal_row_invalid");
    if (row.freshness[choice.index] !== 1) continue;
    while (routes[route + 1] && routes[route + 1].available <= available) {
      route++;
      if (window && routes[route].instrument !== window.instrument && pending?.value != null) {
        const gap = Number((routes[route].available + SECOND_NS - 1n) / SECOND_NS) * 1000;
        if (gap > pending.timestamp) yield pending;
        pending = { timestamp: gap, value: null };
      }
    }
    const raw = row.values[choice.index];
    const value = typeof raw === "number" && Number.isFinite(raw) ? raw : null;
    // The chart axis has second granularity. Round toward the first second at which the signal is available.
    const timestamp = Number((available + SECOND_NS - 1n) / SECOND_NS) * 1000;
    if (!Number.isSafeInteger(timestamp)) throw new Error("replay_signal_clock_invalid");
    const assigned = !window || routes[route]?.instrument === window.instrument;
    if (!assigned && (!pending || pending.value === null)) continue;
    if (pending && pending.timestamp !== timestamp) yield pending;
    pending = { timestamp, value: assigned ? value : null };
  }
  if (seen !== layout.rows) throw new Error("replay_signal_count_mismatch");
  if (pending) yield pending;
}

export async function* openReplaySignals(job: JobReference, layout: SignalLayout, choice: SignalChoice,
  signal: AbortSignal, window?: SignalWindow): AsyncGenerator<SignalPoint> {
  const stream = await streamJobArtifact(job, REPLAY_SIGNAL_TRACE, signal);
  yield* readReplaySignals(stream.pipeThrough(new DecompressionStream("gzip")), layout, choice, window);
}

/** Limit the display to one real sample per time bucket. Retain explicit gaps in neighboring samples. */
export async function replaySignalWindow(job: JobReference, layout: SignalLayout, choice: SignalChoice,
  window: SignalWindow, signal: AbortSignal): Promise<SignalPoint[]> {
  const step = Math.max(1, Math.ceil(Number((window.end - window.start) / 1_000_000n) / 2048));
  const start = Number(window.start / 1_000_000n);
  const buckets = new Map<number, SignalPoint>();
  for await (const point of openReplaySignals(job, layout, choice, signal, window)) {
    buckets.set(Math.floor((point.timestamp - start) / step), point);
  }
  return [...buckets.values()];
}
