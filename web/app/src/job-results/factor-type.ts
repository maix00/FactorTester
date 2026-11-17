export type AnalysisRow = Record<string, unknown>;

function object(value: unknown): AnalysisRow | undefined {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? value as AnalysisRow : undefined;
}

function rows(value: unknown): AnalysisRow[] {
  return Array.isArray(value) ? value.filter((entry): entry is AnalysisRow => object(entry) !== undefined) : [];
}

export function factorTypeResult(value: unknown) {
  const record = object(value);
  const target = object(record?.target_factor);
  if (!record || !target || typeof target.alias !== "string") return null;

  const coverage = rows(record.product_summaries);
  const profileRows = rows(record.product_type_profiles);
  const coverageByProduct = new Map(coverage.map(row => [row.product, row]));
  const profiles = new Map(profileRows.map(row => [
    row.product, { ...coverageByProduct.get(row.product), ...row },
  ]));
  for (const row of coverage) {
    if (!profiles.has(row.product)) profiles.set(row.product, row);
  }

  const matrix = object(record.product_correlation);
  const matrixProducts = Array.isArray(matrix?.products) ? matrix.products : [];
  const matrixValues = Array.isArray(matrix?.matrix) ? matrix.matrix : [];
  const rankings = object(record.category_product_rankings) ?? {};

  return {
    target: target.alias,
    meta: object(record.meta) ?? {},
    best: object(record.best_match) ?? {},
    categories: Object.entries(object(record.category_correlations) ?? {}).map(
      ([category, correlation]) => ({ category, correlation }),
    ),
    references: [...rows(record.reference_factors), ...rows(record.skipped_reference_factors)],
    products: [...profiles.values()],
    rankings,
    matrixProducts,
    matrixValues,
  };
}

export function factorTypeRanking(value: unknown): AnalysisRow[] {
  return rows(value);
}

export function correlationColumn(products: unknown[], matrix: unknown[], index: number): AnalysisRow[] {
  const row = matrix[index];
  if (!Array.isArray(row)) return [];
  return products.map((product, column) => ({ product, correlation: row[column] }));
}

export function analysisNumber(value: unknown, digits: number): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—";
}
