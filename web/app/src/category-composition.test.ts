import assert from "node:assert/strict";
import test from "node:test";
import {
  canCreateCategoryComposition,
  categoryCompositionOptions,
  hasCategoryComposition,
} from "./category-composition.ts";

const categories = [
  { id: "asset", alias: "Asset", composable: true },
  { id: "region", title_zh: "Region", composable: true },
  { id: "disabled", name: "Disabled", composable: false },
  { id: "asset×region", is_composite: true, parent_category_ids: ["region", "asset"] },
];

test("composition options preserve category identities and exclude non-composable rows", () => {
  assert.deepEqual(categoryCompositionOptions(categories), [
    { value: "asset", label: "Asset" },
    { value: "region", label: "Region" },
    { value: "asset×region", label: "asset×region" },
  ]);
});

test("category composition requires two distinct options and prevents duplicates", () => {
  assert.equal(canCreateCategoryComposition(categories, ["asset", "region"]), false);
  assert.equal(hasCategoryComposition(categories, ["region", "asset"]), true);
  assert.equal(canCreateCategoryComposition(categories, ["asset", "asset"]), false);
  assert.equal(canCreateCategoryComposition(categories, ["asset", "disabled"]), false);
  assert.equal(canCreateCategoryComposition(categories, ["asset", "missing"]), false);
  assert.equal(canCreateCategoryComposition(categories, ["asset"]), false);
});
