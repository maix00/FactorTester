import i18n from "./i18n.ts";

export function currentLocale(): string {
  return i18n.language.startsWith("en") ? "en-US" : "zh-CN";
}

export function formatNumber(value: number, options: Intl.NumberFormatOptions = {}): string {
  return new Intl.NumberFormat(currentLocale(), options).format(value);
}

export function formatMoney(value: number, currency: string, options: Intl.NumberFormatOptions = {}): string {
  return new Intl.NumberFormat(currentLocale(), { style: "currency", currency, ...options }).format(value);
}

// Bounded reuse avoids constructing Intl formatters for every visible table row/tick.
const dateFormatters = new Map<string, Intl.DateTimeFormat>();
export function dateFormatter(options: Intl.DateTimeFormatOptions = {}): Intl.DateTimeFormat {
  const resolved = { ...options, timeZone: options.timeZone ?? Intl.DateTimeFormat().resolvedOptions().timeZone };
  const key = JSON.stringify([currentLocale(), Object.entries(resolved).sort(([a], [b]) => a.localeCompare(b))]);
  let formatter = dateFormatters.get(key);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(currentLocale(), resolved);
    if (dateFormatters.size >= 64) dateFormatters.delete(dateFormatters.keys().next().value!);
    dateFormatters.set(key, formatter);
  }
  return formatter;
}

export function formatDate(
  value: string | number | Date,
  options: Intl.DateTimeFormatOptions & { timeZone?: string } = {},
  numericUnit: "seconds" | "milliseconds" = "seconds",
): string {
  // Civil dates denote calendar days, not midnight UTC instants. Never shift them
  // across a day boundary when the visitor is west of UTC or selects a display zone.
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const date = new Date(`${value}T00:00:00Z`);
    if (!Number.isFinite(date.getTime()) || date.toISOString().slice(0, 10) !== value) return "—";
    return dateFormatter({ ...options, timeZone: "UTC" }).format(date);
  }
  // Manager metadata uses Unix seconds; callers with epoch milliseconds opt in explicitly.
  const date = value instanceof Date ? value : new Date(typeof value === "number" && numericUnit === "seconds" ? value * 1000 : value);
  if (!Number.isFinite(date.getTime())) return "—";
  return dateFormatter(options).format(date);
}
