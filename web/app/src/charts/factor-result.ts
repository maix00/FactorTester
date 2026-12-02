import type { Indicator } from "./runtime.ts";
export type FactorSeries = { product?: string; name?: string; code?: string; layer?: string; desc?: string; factor_alias?: string; factor_ref?: string; math_expr?: string; dates: unknown[]; values: unknown[] };
export type FactorModel = { series: FactorSeries[]; products: unknown[]; factor: Record<string, any>; meta: Record<string, any>; payload: Record<string, any> };

function asRecord(value: unknown): Record<string, any> {
  return value && typeof value === "object" && !Array.isArray(value)
    ? value as Record<string, any>
    : {};
}

export function buildFactorModel(value: unknown): FactorModel {
  let payload = asRecord(value);
  for (let index = 0; index < 3; index += 1) {
    const nested = payload.result || payload.payload;
    if (!nested || typeof nested !== "object" || Array.isArray(nested)) break;
    payload = asRecord(nested);
  }
  const series = (Array.isArray(payload.series) ? payload.series : [])
    .filter((item): item is FactorSeries => item && Array.isArray(item.dates) && Array.isArray(item.values));
  return {
    payload,
    factor: asRecord(payload.factor),
    series,
    products: Array.isArray(payload.products) ? payload.products : [],
    meta: asRecord(payload.meta),
  };
}

export function factorProductIdentity(item: Partial<FactorSeries>): string {
  return String(item.product || item.name || item.code || "");
}

export function factorSeriesIdentity(item: Partial<FactorSeries>): string {
  const name = factorProductIdentity(item);
  const layer = String(item.layer || "");
  return layer ? `${name} · ${layer}` : name;
}

export function factorSeriesLabel(item: Partial<FactorSeries>): string {
  const name = factorSeriesIdentity(item);
  const desc = String(item.desc || "");
  if (!desc || desc === name || name.endsWith(` · ${desc}`)) return name;
  return `${name} · ${desc}`;
}

export function factorPriceRequest(
  configuration: unknown,
  product: string,
  fallbackFrequency = "DAY1",
): Record<string, unknown> {
  const source = asRecord(configuration);
  const root = asRecord(asRecord(source.configuration).payload || source.payload || source);
  const analysis = asRecord(
    asRecord(root.analyses).factor_evaluation
      || root.factor_evaluation
      || root.analysis
      || root,
  );
  const values = { ...analysis, ...asRecord(asRecord(analysis.execution).settings) };
  return {
    product_name: product,
    freq: values.frequency || fallbackFrequency || "DAY1",
    adjusted: String(values.price_type || "adjusted") === "adjusted",
    start_date: values.start_date || undefined,
    end_date: values.end_date || undefined,
  };
}
export function seriesArtifact(items: Record<string, any>[], factorEvaluation = false): string | undefined {
  return items.find((item) => item.state === "active" && item.name === "factor_series_data")?.name
    || (factorEvaluation ? items.find((item) => item.state === "active" && item.name === "result")?.name : undefined);
}
export function factorIndicators(series: FactorSeries[], timestampOf: (time: unknown) => number): Indicator[] {
  return series.map((item, index) => ({ id: String(index), label: `F${index + 1}`, points: item.dates.map((date, position) => {
    const raw = item.values[position], numeric = Number(raw);
    return { timestamp: timestampOf(date), value: raw === null || raw === undefined || raw === "" || !Number.isFinite(numeric) ? null : numeric };
  }).filter((point) => Number.isFinite(point.timestamp)) }));
}

/** Use result observation bounds only when the frozen settings omit bounds. */
export function observationBounds(series: FactorSeries[], timestampOf: (time: unknown) => number): { start_date?: string; end_date?: string } {
  let first = Infinity, last = -Infinity;
  for (const item of series) for (const date of item.dates) {
    const value = timestampOf(date);
    if (Number.isFinite(value)) { first = Math.min(first, value); last = Math.max(last, value); }
  }
  return Number.isFinite(first) && Number.isFinite(last) ? { start_date: new Date(first).toISOString(), end_date: new Date(last).toISOString() } : {};
}

/** Non-Bar research must not infer an OHLC/market feed from its product ID. */
export function isResearchColumnResult(...values: unknown[]): boolean {
  const visit = (value: unknown, depth: number): boolean => {
    if (depth > 5 || !value || typeof value !== "object" || Array.isArray(value)) return false;
    const row = value as Record<string, any>;
    if (row.input_kind === "research_columns") return true;
    return [row.result, row.configuration, row.job_spec, row.run_spec,
      row.analyses?.factor_evaluation, row.execution, row.settings].some(child => visit(child, depth + 1));
  };
  return values.some(value => visit(value, 0));
}

export function factorDatesAreCivil(series: FactorSeries[]): boolean {
  return series.length > 0 && series.every(item => item.dates.length > 0 &&
    item.dates.every(value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)));
}


/** Short display only; the complete ref remains the selection value and title. */
export function factorProductLabel(product: string, series: FactorSeries[]): string {
  const desc = series.find(item => factorProductIdentity(item) === product)?.desc;
  const suffix = product.includes(":") ? product.slice(product.lastIndexOf(":") + 1) : "";
  if (desc && desc !== product) return suffix && suffix.length <= 16 && suffix !== desc ? `${suffix} · ${desc}` : desc;
  return product.length > 20 && product.includes(":") ? product.slice(product.lastIndexOf(":") + 1) : product;
}
