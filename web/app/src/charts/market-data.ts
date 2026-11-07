export type MarketBar = {
  timestamp: number;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number | null;
  openInterest: number | null;
};

function rowsOf(payload: unknown): unknown[] {
  if (Array.isArray(payload)) return payload;
  if (!payload || typeof payload !== "object") return [];
  const record = payload as Record<string, unknown>;
  if (Array.isArray(record.data)) return record.data;
  if (Array.isArray(record.rows)) return record.rows;
  return [];
}

export function timestampOf(value: unknown): number {
  const numeric = Number(value);
  if (Number.isFinite(numeric)) {
    if (Math.abs(numeric) >= 1e18) return numeric / 1e6;
    if (Math.abs(numeric) >= 1e15) return numeric / 1e3;
    return Math.abs(numeric) < 1e11 ? numeric * 1000 : numeric;
  }
  const parsed = Date.parse(String(value || ""));
  return Number.isFinite(parsed) ? parsed : Number.NaN;
}

function finiteOrNull(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : null;
}

function first(fields: Record<string, unknown>, ...keys: string[]): unknown {
  for (const key of keys) if (fields[key] !== undefined) return fields[key];
  return undefined;
}

function normalizeBar(row: unknown): MarketBar | null {
  if (Array.isArray(row)) {
    return barOf(row[0], row[1], row[2], row[3], row[4], row[5], row[6]);
  }
  if (!row || typeof row !== "object") return null;
  const fields = Object.fromEntries(
    Object.entries(row).map(([key, value]) => [String(key).toLowerCase(), value]),
  );
  return barOf(
    first(fields, "timestamp", "datetime", "date", "time", "index"),
    first(fields, "open", "o"),
    first(fields, "high", "h"),
    first(fields, "low", "l"),
    first(fields, "close", "c"),
    first(fields, "volume", "vol", "v"),
    first(fields, "open_interest", "openinterest", "oi"),
  );
}

function barOf(
  rawTime: unknown,
  open: unknown,
  high: unknown,
  low: unknown,
  close: unknown,
  volume: unknown,
  openInterest: unknown,
): MarketBar | null {
  const timestamp = timestampOf(rawTime);
  const values = [open, high, low, close].map(Number);
  if (!Number.isFinite(timestamp) || values.some((value) => !Number.isFinite(value))) {
    return null;
  }
  return {
    timestamp,
    open: values[0], high: values[1], low: values[2], close: values[3],
    volume: finiteOrNull(volume),
    openInterest: finiteOrNull(openInterest),
  };
}

export function barsOf(payload: unknown): MarketBar[] {
  return rowsOf(payload).map(normalizeBar).filter((bar): bar is MarketBar => bar !== null)
    .sort((left, right) => left.timestamp - right.timestamp);
}
