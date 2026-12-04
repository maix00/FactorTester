import assert from "node:assert/strict";
import test from "node:test";
import { strategyMatchesAnalysis, appendStrategy, patchStrategy, configurationStrategies, strategyDefaults, strategySchema, templateInputs, visibleStrategyFields, TEMPLATE_PATH, LIBRARY_PATH, type StrategyChoice } from "./strategies.ts";
import { parseDraft, readPath } from "./draft.ts";

const choice: StrategyChoice = { strategy_ref: "public:group", template_ref: "public:group", revision_ref: "public:group:1", name: "Group",
  configuration_schema: { fields: [
    { key: "signal", label: "Signal", type: "factor_ref", required: true },
    { key: "product_group_ref", label: "Products", type: "product_group_ref", required: true },
    { key: "split_count", label: "Count", type: "integer", default: 5 },
    { key: "group_index", label: "Index", type: "integer", default: 1, maximum_from: "split_count" },
  ] } };
const factor = { schema_version: 2, ref: "factor:v2:example", identity: { immutable: true } };
const text = JSON.stringify({ shared: { factors: [] }, analyses: {}, extension: { preserve: [0, false, null] } });
const screenedChoice: StrategyChoice = { ...choice, configuration_schema: { fields: [
  { key: "signal", label: "Signal", type: "factor_ref", required: true },
  { key: "screen", label: "Screen", type: "factor_ref", required_when: { screen_rule: ["gte", "lte", "between"] }, visible_when: { screen_rule: ["gte", "lte", "between"] } },
  { key: "product_group_ref", label: "Products", type: "product_group_ref", required: true },
  { key: "split_count", label: "Count", type: "integer", default: 5 },
  { key: "group_index", label: "Index", type: "integer", default: 1, maximum_from: "split_count" },
  { key: "screen_rule", label: "Screen rule", type: "enum", values: ["disabled", "gte", "lte", "between"], default: "disabled" },
  { key: "screen_lower", label: "Lower", type: "number", default: 0, visible_when: { screen_rule: ["gte", "between"] } },
  { key: "screen_upper", label: "Upper", type: "number", default: 0, visible_when: { screen_rule: ["lte", "between"] } },
] } };
const policyChoice: StrategyChoice = { ...choice, configuration_schema: { fields: [
  { key: "signal", label: "Signal", type: "factor_ref", required: true },
  { key: "sizing", label: "Sizing", type: "factor_ref", required_when: { allocation_policy: ["factor_sizing"] }, visible_when: { allocation_policy: ["factor_sizing"] } },
  { key: "product_group_ref", label: "Products", type: "product_group_ref", required: true },
  { key: "allocation_policy", label: "Allocation", type: "enum", values: ["equal_notional", "factor_sizing", "inverse_volatility"], default: "equal_notional" },
  { key: "sizing_transform", label: "Transform", type: "enum", values: ["proportional", "inverse"], default: "proportional", visible_when: { allocation_policy: ["factor_sizing"] } },
  { key: "volatility_lookback", label: "Lookback", type: "integer", minimum: 2, default: 20, visible_when: { allocation_policy: ["inverse_volatility"] } },
] } };

test("strategy metadata supplies defaults, required roles and dependent bounds", () => {
  assert.deepEqual(strategyDefaults(choice), { split_count: 5, group_index: 1 });
  const schema = strategySchema(choice, { split_count: 8 });
  assert.deepEqual(schema.required, ["signal", "product_group_ref"]);
  assert.equal((schema.properties as any).group_index.maximum, 8);
});

test("margin target authoring uses the exclusive bound from the strategy schema", () => {
  const marginChoice: StrategyChoice = { ...choice, configuration_schema: { fields: [
    { key: "margin_target_ratio", label: "Initial margin target", type: "number",
      default: 0, minimum: 0, exclusiveMaximum: 1 },
  ] } };
  assert.deepEqual(strategyDefaults(marginChoice), { margin_target_ratio: 0 });
  assert.deepEqual((strategySchema(marginChoice, {}) as any).properties.margin_target_ratio, {
    title: "Initial margin target", type: "number", minimum: 0, exclusiveMaximum: 1,
  });
  assert.deepEqual(templateInputs(marginChoice, { margin_target_ratio: 0.02 }).parameters,
    { margin_target_ratio: 0.02 });
});

test("template strategy fields preserve the server-owned lot rounding policy", () => {
  const roundingChoice: StrategyChoice = { ...choice, configuration_schema: { fields: [
    { key: "signal", label: "Signal", type: "factor_ref", required: true },
    { key: "product_group_ref", label: "Products", type: "product_group_ref", required: true },
    { key: "quantity_rounding_policy", label: "Order quantity rounding", type: "enum",
      values: ["floor_to_lot", "nearest_lot"], default: "floor_to_lot" },
  ] } };
  const defaults = strategyDefaults(roundingChoice);
  assert.equal(defaults.quantity_rounding_policy, "floor_to_lot");
  assert.deepEqual((strategySchema(roundingChoice, defaults) as any).properties.quantity_rounding_policy.enum,
    ["floor_to_lot", "nearest_lot"]);
  assert.deepEqual(templateInputs(roundingChoice, {
    ...defaults, signal: factor.ref, product_group_ref: "products:rates",
    quantity_rounding_policy: "nearest_lot",
  }).parameters, { quantity_rounding_policy: "nearest_lot" });
});

test("screen fields appear and become required only while the screen rule is active", () => {
  const disabledValues = strategyDefaults(screenedChoice);
  const disabled = strategySchema(screenedChoice, disabledValues) as any;
  assert.deepEqual(disabled.required, ["signal", "product_group_ref"]);
  assert.equal("screen" in disabled.properties, false);
  assert.equal("screen_lower" in disabled.properties, false);

  const activeValues = { ...disabledValues, screen_rule: "between" };
  const active = strategySchema(screenedChoice, activeValues) as any;
  assert.deepEqual(active.required, ["signal", "screen", "product_group_ref"]);
  assert.equal("screen_lower" in active.properties, true);
  assert.equal("screen_upper" in active.properties, true);
  assert.deepEqual(templateInputs(screenedChoice, {
    ...activeValues, signal: factor.ref, screen: "", product_group_ref: "products:rates",
  }).factor_bindings, { signal: factor.ref, screen: "" });

  assert.deepEqual(templateInputs(screenedChoice, {
    ...disabledValues, signal: factor.ref, screen: factor.ref, product_group_ref: "products:rates",
  }).factor_bindings, { signal: factor.ref });
});

test("strategy-owned policy schema reveals only conditional sizing inputs", () => {
  const defaults = strategyDefaults(policyChoice);
  assert.deepEqual(visibleStrategyFields(policyChoice, defaults).map((field) => field.key), [
    "signal", "product_group_ref", "allocation_policy",
  ]);
  assert.deepEqual(strategySchema(policyChoice, defaults).required, ["signal", "product_group_ref"]);

  const sizingValues = { ...defaults, allocation_policy: "factor_sizing" };
  assert.deepEqual(visibleStrategyFields(policyChoice, sizingValues).map((field) => field.key), [
    "signal", "sizing", "product_group_ref", "allocation_policy", "sizing_transform",
  ]);
  assert.deepEqual(strategySchema(policyChoice, sizingValues).required, [
    "signal", "sizing", "product_group_ref",
  ]);
  assert.deepEqual(templateInputs(policyChoice, {
    ...sizingValues, signal: factor.ref, sizing: "factor:v2:sizing", product_group_ref: "products:rates",
  }).factor_bindings, { signal: factor.ref, sizing: "factor:v2:sizing" });

  const volatilityValues = { ...defaults, allocation_policy: "inverse_volatility" };
  assert.equal(visibleStrategyFields(policyChoice, volatilityValues).some((field) => field.key === "volatility_lookback"), true);
  assert.equal(visibleStrategyFields(policyChoice, volatilityValues).some((field) => field.key === "sizing"), false);
});

test("public strategy owns factor bindings and retains frozen dependencies and extensions", () => {
  const value = parseDraft(appendStrategy(text, choice, { signal: factor.ref, product_group_ref: "products:treasuries", split_count: 5, group_index: 1 }, "group-1", [factor])).value!;
  const bindings = readPath(value, TEMPLATE_PATH) as any[];
  assert.deepEqual(bindings[0].factor_bindings, { signal: factor.ref });
  assert.deepEqual(bindings[0].parameters, { split_count: 5, group_index: 1 });
  assert.deepEqual(readPath(value, LIBRARY_PATH), []);
  assert.deepEqual(value.extension, { preserve: [0, false, null] });
  assert.deepEqual(readPath(value, ["shared", "factors"]), [factor]);
});

test("library strategies pin exact revision and reject duplicate target IDs", () => {
  const library: StrategyChoice = { name: "Custom", strategy_ref: "strategy:custom", current_revision: { revision_ref: "revision:2", source_sha256: "digest" } };
  const next = appendStrategy(text, library, {}, "custom-1", []);
  const value = parseDraft(next).value!;
  assert.deepEqual((readPath(value, LIBRARY_PATH) as any[])[0].source, { kind: "library", strategy_ref: "strategy:custom", revision_ref: "revision:2", source_sha256: "digest" });
  assert.throws(() => appendStrategy(next, choice, {}, "custom-1", []), /Duplicate/);
  assert.throws(() => appendStrategy(text, { name: "Missing", strategy_ref: "strategy:missing" }, {}, "missing", []), /revision/);
});

test("adding a strategy never overwrites a richer configuration-local frozen factor", () => {
  const rich = { ...factor, temporary: true, source_code: "source" };
  const next = JSON.stringify({ shared: { factors: [rich] }, analyses: {} });
  const result = parseDraft(appendStrategy(next, choice, { signal: factor.ref }, "test", [factor])).value!;
  assert.deepEqual(readPath(result, ["shared", "factors"]), [rich]);
});

test("strategy edits preserve binding identity, ordering, and unrelated fields", () => {
  const first = appendStrategy(text, choice, {}, "first", []);
  const second = appendStrategy(first, choice, {}, "second", []);
  const edited = patchStrategy(second, "tr-strategy-binding:first", { parameters: { group_index: 2 }, binding_id: "wrong" });
  const records = configurationStrategies(edited);
  assert.deepEqual(records.map(({ binding }) => binding.binding_id), ["tr-strategy-binding:first", "tr-strategy-binding:second"]);
  assert.deepEqual(records[0].binding.parameters, { group_index: 2 });
  assert.equal(patchStrategy(edited, "missing", {}), edited);
  assert.deepEqual(parseDraft(edited).value!.extension, { preserve: [0, false, null] });
});

test("screening-only uses ordinary schema editor without dummy factor or product group", () => {
  const screening: StrategyChoice = { name: "Screening", strategy_ref: "research-screening:source-pools", template_ref: "research-screening:source-pools", revision_ref: "screening:revision:1", execution: "screening_only", binding_path: ["analyses", "screening", "strategy_bindings"], configuration_schema: {fields:[
    {key:"source_snapshot_ref",label:"Snapshot",type:"string",required:true},
    {key:"capacity__fraction",label:"Capacity",type:"number",minimum:0.000001,maximum:1,default:0.5},
    {key:"rank__revision",label:"Rank",type:"enum",values:["relative.v1","drawdown.v1"],default:"relative.v1"},
  ]}};
  const added=appendStrategy(text,screening,{source_snapshot_ref:"fund-product:frozen",capacity__fraction:0.5,rank__revision:"relative.v1"},"screening",[]);
  const row=configurationStrategies(added).find(row=>row.binding.strategy_id==="screening")!;
  assert.deepEqual(row.path,["analyses","screening","strategy_bindings"]);
  assert.equal(row.binding.factor_bindings,undefined);
  assert.equal(row.binding.product_group_ref,undefined);
  assert.equal(readPath(parseDraft(added).value, LIBRARY_PATH),undefined);
  const edited=patchStrategy(added,String(row.binding.binding_id),{parameters:{...row.binding.parameters as Record<string, unknown>,capacity__fraction:0.25}});
  assert.equal((configurationStrategies(edited)[0].binding.parameters as any).capacity__fraction,0.25);
  assert.deepEqual(readPath(parseDraft(edited).value,["shared","factors"]),[]);
});


test("strategy catalogs stay in the registered analysis scope",()=>{
  assert.equal(strategyMatchesAnalysis(choice,"backtest"),true);
  assert.equal(strategyMatchesAnalysis(choice,"screening"),false);
  const snapshot={...choice,binding_path:["analyses","screening","strategy_bindings"]};
  assert.equal(strategyMatchesAnalysis(snapshot,"screening"),true);
  assert.equal(strategyMatchesAnalysis(snapshot,"backtest"),false);
  assert.equal(strategyMatchesAnalysis(snapshot),true);
});
