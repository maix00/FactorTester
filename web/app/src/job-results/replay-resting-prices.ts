import { streamJobArtifact } from "../artifacts.ts";
import type { JobReference } from "../job-model.ts";
import type { OrderPriceLine } from "../charts/workbench/order-price-primitive.ts";
import { csvRows } from "./execution-ledger.ts";
import type { FrozenReplayBar } from "./replay-market.ts";

export const RESTING_PRICES_FILE = "resting_prices.csv.gz";
export const MAX_CHART_PRICE_LINES = 4096;
const HEADER = "client_order_id,instrument_id,strategy_id,side,start_ns,end_ns,price,leaves_qty";

export type PriceWindow = { instrument: string; start: bigint; end: bigint; query: string };
export type OrderPriceProjection = { lines: OrderPriceLine[]; matches: number };

export async function readRestingPrices(source: ReadableStream<Uint8Array<ArrayBuffer>>,
  window: PriceWindow): Promise<OrderPriceProjection> {
  const result: OrderPriceProjection = { lines: [], matches: 0 };
  const query = window.query.trim().toLowerCase();
  let header = false;
  for await (const row of csvRows(source)) {
    if (!header) {
      if (row.join(",") !== HEADER) throw new Error("resting_prices_header_invalid");
      header = true;
      continue;
    }
    if (row.length !== 8) throw new Error("resting_prices_row_invalid");
    const [order, instrument, strategy, side, start, end, price, leaves] = row;
    if (instrument !== window.instrument ||
        (query && !order.toLowerCase().includes(query) && !strategy.toLowerCase().includes(query))) continue;
    if (!/^\d+$/.test(start) || !/^\d+$/.test(end) || !price || !leaves ||
        (side !== "BUY" && side !== "SELL")) throw new Error("resting_prices_row_invalid");
    const from = BigInt(start), to = BigInt(end);
    if (to <= from || !Number.isFinite(Number(price))) throw new Error("resting_prices_row_invalid");
    const lower = from < window.start ? window.start : from;
    const upper = to > window.end ? window.end : to;
    if (upper <= lower) continue;
    result.matches++;
    if (result.lines.length < MAX_CHART_PRICE_LINES) result.lines.push({
      from: Number(lower) / 1_000_000, to: Number(upper) / 1_000_000,
      price: Number(price), side,
    });
  }
  if (!header) throw new Error("resting_prices_header_invalid");
  return result;
}

export async function replayRestingPrices(job: JobReference, instrument: string, bars: FrozenReplayBar[],
  query: string, signal: AbortSignal): Promise<OrderPriceProjection> {
  const stream = await streamJobArtifact(job, RESTING_PRICES_FILE, signal);
  return readRestingPrices(stream.pipeThrough(new DecompressionStream("gzip")), {
    instrument, query, start: BigInt(bars[0].availableNs), end: BigInt(bars[bars.length - 1].availableNs),
  });
}
