import assert from "node:assert/strict";
import { test } from "node:test";
import { analysisNumber, correlationColumn, factorTypeResult } from "./factor-type.ts";

test("joins product coverage without changing the analyzer's ranking order", () => {
  const result = factorTypeResult({
    target_factor: { alias: "Factor|N:20" },
    product_type_profiles: [{ product: "TL.CFE", best_score: 0.8 }],
    product_summaries: [{ product: "T.CFE", count: 0 }, { product: "TL.CFE", count: 82 }],
  });
  assert.deepEqual(result?.products, [
    { product: "TL.CFE", count: 82, best_score: 0.8 }, { product: "T.CFE", count: 0 },
  ]);
  assert.equal(factorTypeResult({ partial: true }), null);
});

test("projects only the selected matrix row and keeps zero distinct from missing", () => {
  const products = ["TL.CFE", "T.CFE"];
  const matrix = [[1, 0], [0, 1]];
  assert.deepEqual(correlationColumn(products, matrix, 1), [
    { product: "TL.CFE", correlation: 0 }, { product: "T.CFE", correlation: 1 },
  ]);
  assert.deepEqual(correlationColumn(products, matrix, 2), []);
  assert.equal(analysisNumber(0, 4), "0.0000");
  assert.equal(analysisNumber(null, 4), "—");
  assert.equal(analysisNumber(NaN, 4), "—");
});
