import assert from "node:assert/strict";
import test from "node:test";
import { parseDraft, readPath } from "./draft.ts";
import { productScopeFor, setProductGroupReference, setProductPaths } from "./product-scope.ts";

const initial = (analysis: string, fields: Record<string, unknown> = {}): string => JSON.stringify({
  schema_version: 3,
  shared: { product_selections: {} },
  analyses: { [analysis]: { execution: { settings: {} }, ...fields } },
  ui: {},
});

test("manual paths freeze as one inline product selection and preserve runner reference", () => {
  const text = setProductPaths(initial("factor_evaluation"), "factor_evaluation",
    ["Product/Futures/T", "Product/Futures/TL"], undefined, () => "inline:test-scope");
  const value = parseDraft(text).value!;
  assert.equal(readPath(value, ["analyses", "factor_evaluation", "product_path_selection_id"]), "inline:test-scope");
  assert.equal(readPath(value, ["analyses", "factor_evaluation", "execution", "settings", "product_path_selection_id"]), "inline:test-scope");
  assert.deepEqual(readPath(value, ["shared", "product_selections", "inline:test-scope"]), {
    id: "inline:test-scope", product_path_selection_id: "inline:test-scope",
    label: "Selected product paths", paths: ["Product/Futures/T", "Product/Futures/TL"],
    selected_paths: ["Product/Futures/T", "Product/Futures/TL"],
    source_type: "manual_selection", source_key: "inline:test-scope",
  });
  assert.deepEqual(productScopeFor(value, "factor_evaluation"), {
    ref: "inline:test-scope", mode: "paths", paths: ["Product/Futures/T", "Product/Futures/TL"],
  });
});

test("IC path selection belongs to its typed configuration group", () => {
  const text = setProductPaths(initial("ic", { configuration_groups: [{ config_group_id: "ic-1", methods: ["rank"] }] }),
    "ic", ["Product/Futures/T"], { entry_delay_bars: 0 }, () => "inline:ic-scope");
  const value = parseDraft(text).value!;
  assert.equal(readPath(value, ["analyses", "ic", "configuration_groups", "0", "product_scope_ref"]), "inline:ic-scope");
  assert.deepEqual(readPath(value, ["analyses", "ic", "configuration_groups", "0", "methods"]), ["rank"]);
  assert.deepEqual(productScopeFor(value, "ic"), {
    ref: "inline:ic-scope", mode: "paths", paths: ["Product/Futures/T"],
  });
});

test("switching from custom paths to a saved group removes only the stale inline scope", () => {
  const custom = setProductPaths(initial("factor_evaluation"), "factor_evaluation",
    ["Product/Futures/T"], undefined, () => "inline:old");
  const value = parseDraft(setProductGroupReference(custom, "factor_evaluation", "product-group:rates")).value!;
  assert.equal(readPath(value, ["analyses", "factor_evaluation", "execution", "settings", "product_path_selection_id"]), "product-group:rates");
  assert.equal(readPath(value, ["shared", "product_selections", "inline:old"]), undefined);
  assert.deepEqual(productScopeFor(value, "factor_evaluation"), {
    ref: "product-group:rates", mode: "group", paths: [],
  });
});

