import { streamJobArtifact } from "../artifacts.ts";
import type { JobReference } from "../job-model.ts";

export type LedgerKind = "orders" | "fills" | "events";
type LedgerColumn = "client_order_id" | "instrument_id" | "strategy_id" | "account_id" |
  "side" | "quantity" | "price" | "filled_qty" | "status" | "timestamp" | "trade_id" | "sequence" | "event_type" | "reason";
export type LedgerRow = Partial<Record<LedgerColumn, string>> & { index: number };
export type LedgerFilter = { query: string; order?: string; instrument?: string };
export const LEDGER_KINDS: LedgerKind[] = ["orders", "fills", "events"];
const FILE_BASE: Record<LedgerKind, string> = { orders: "orders", fills: "fills", events: "order_events" };
const MAX_RECORD_CHARS = 256 * 1024;

export function executionLedgerFiles(files: string[]): Partial<Record<LedgerKind, string>> {
  return Object.fromEntries(LEDGER_KINDS.flatMap(kind => {
    const base = FILE_BASE[kind];
    const name = [`${base}.csv`, `${base}.csv.gz`].find(candidate => files.includes(candidate));
    return name ? [[kind, name]] : [];
  }));
}

export async function* csvRows(stream: ReadableStream<Uint8Array<ArrayBuffer>>): AsyncGenerator<string[]> {
  const reader = stream.pipeThrough(new TextDecoderStream("utf-8", { fatal: true })).getReader();
  let fields: string[] = [], field = "", state: "empty" | "bare" | "quoted" | "closed" = "empty";
  let skipLF = false, recordSize = 0, exhausted = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) { exhausted = true; break; }
      for (const char of value) {
        if (skipLF) {
          skipLF = false;
          if (char === "\n") continue;
        }
        if (++recordSize > MAX_RECORD_CHARS) throw new Error("ledger_record_too_large");
        if (state === "quoted") {
          if (char === '"') state = "closed";
          else field += char;
        } else if (state === "closed" && char === '"') {
          field += char;
          state = "quoted";
        } else if (char === ",") {
          fields.push(field);
          field = "";
          state = "empty";
        } else if (char === "\r" || char === "\n") {
          skipLF = char === "\r";
          if (fields.length || field || state === "closed") yield [...fields, field];
          fields = [];
          field = "";
          state = "empty";
          recordSize = 0;
        } else if (state === "empty" && char === '"') {
          state = "quoted";
        } else {
          if (state === "closed" || char === '"') throw new Error("ledger_invalid_csv");
          state = "bare";
          field += char;
        }
      }
    }
    if (state === "quoted") throw new Error("ledger_invalid_csv");
    if (fields.length || field || state === "closed") yield [...fields, field];
  } finally {
    if (!exhausted) await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

const COMMON = {
  client_order_id: "client_order_id", instrument_id: "instrument_id",
  strategy_id: "strategy_id", account_id: "account_id",
} as const;
const COLUMNS: Record<LedgerKind, Partial<Record<LedgerColumn, string>>> = {
  orders: { ...COMMON, side: "side", quantity: "quantity", price: "price",
    filled_qty: "filled_qty", status: "status", timestamp: "ts_init" },
  fills: { ...COMMON, side: "order_side", quantity: "last_qty", price: "last_px",
    timestamp: "ts_event", trade_id: "trade_id" },
  events: { ...COMMON, side: "order_side", quantity: "last_qty", price: "last_px", timestamp: "ts_event",
    trade_id: "trade_id", event_type: "type", sequence: "sequence", reason: "reason" },
};

export async function* executionLedgerRows(
  stream: ReadableStream<Uint8Array<ArrayBuffer>>, kind: LedgerKind, filter: LedgerFilter, compressed = false,
): AsyncGenerator<LedgerRow> {
  const source = compressed ? stream.pipeThrough(new DecompressionStream("gzip")) : stream;
  let headerSize = 0;
  let columns: [LedgerColumn, number][] = [];
  let index = 0;
  const query = filter.query.trim().toLowerCase();
  for await (const fields of csvRows(source)) {
    if (!headerSize) {
      // Pandas emits one empty header for ledgers with zero records.
      if (fields.length === 1 && !fields[0]) continue;
      if (!fields.includes("client_order_id") || !fields.includes("instrument_id") ||
          new Set(fields).size !== fields.length) throw new Error("ledger_invalid_header");
      headerSize = fields.length;
      columns = Object.entries(COLUMNS[kind]).flatMap(([key, name]) => {
        const position = fields.indexOf(name);
        return position < 0 ? [] : [[key as LedgerColumn, position]];
      });
      continue;
    }
    if (fields.length !== headerSize) throw new Error("ledger_invalid_csv");
    const row: LedgerRow = { index: index++ };
    for (const [column, position] of columns) if (fields[position]) row[column] = fields[position];
    if (filter.order && row.client_order_id !== filter.order) continue;
    if (filter.instrument && row.instrument_id !== filter.instrument) continue;
    if (query && ![row.client_order_id, row.instrument_id, row.strategy_id, row.account_id, row.trade_id, row.event_type]
      .some(value => value?.toLowerCase().includes(query))) continue;
    yield row;
  }
}

export async function* openExecutionLedger(job: JobReference, name: string, kind: LedgerKind,
  filter: LedgerFilter, signal: AbortSignal): AsyncGenerator<LedgerRow> {
  const stream = await streamJobArtifact(job, name, signal);
  try {
    yield* executionLedgerRows(stream, kind, filter, name.endsWith(".gz"));
  } finally {
    await stream.cancel().catch(() => {});
  }
}

export function ledgerTimestamp(value?: string): string {
  if (!value) return "";
  if (/^\d+$/.test(value)) {
    const nanos = BigInt(value);
    const date = new Date(Number(nanos / 1_000_000n));
    if (!Number.isFinite(date.getTime())) return value;
    return date.toISOString().replace(/\.\d{3}Z$/, `.${(nanos % 1_000_000_000n).toString().padStart(9, "0")}Z`);
  }
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value;
  const fractional = /:(?:\d{2})\.(\d+)/.exec(value)?.[1];
  return fractional ? date.toISOString().replace(/\.\d{3}Z$/, `.${fractional}Z`) : date.toISOString();
}
