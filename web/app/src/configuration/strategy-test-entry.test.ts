import assert from "node:assert/strict";
import test from "node:test";
import { readStrategyTemplate, type StrategyChoice } from "./strategies.ts";
import { seedStrategyTestPlan } from "./strategy-test-entry.ts";

const template: StrategyChoice = {
  name: "Threshold", strategy_ref: "template:threshold", template_ref: "template:threshold",
  revision_ref: "revision:4", configuration_schema: { fields: [
    {key: "signal", type: "factor_ref", label: "Signal", required: true},
    {key: "entry_threshold", type: "number", label: "Entry", default: 1},
  ] },
};
const emptyPlan = JSON.stringify({
  run_spec: { analyses: ["ic"], output_requests: ["ic-series"], configuration: { shared: {}, analyses: {} } },
  execution: { mode: "auto", manager_id: "", bundles: [] },
});

test("strategy entry preserves the selected revision and leaves outputs and factor choices explicit", () => {
  const seeded = JSON.parse(seedStrategyTestPlan(emptyPlan, template) || "{}");
  const [binding] = seeded.run_spec.configuration.analyses.backtest.factor_strategy_bindings;
  assert.equal(binding.template_ref, template.template_ref);
  assert.equal(binding.revision_ref, "revision:4");
  assert.deepEqual(binding.parameters, { entry_threshold: 1 });
  assert.deepEqual(binding.factor_bindings, {});
  assert.deepEqual(seeded.run_spec.analyses, ["backtest"]);
  assert.deepEqual(seeded.run_spec.output_requests, []);
  assert.equal(seedStrategyTestPlan(JSON.stringify(seeded), template), null);
});

test("strategy entry validates that the server returned the requested revision", async t => {
  const fetch = t.mock.method(globalThis, "fetch", async (url: string) => {
    assert.match(url, /template%3Athreshold\?revision_ref=revision%3A4$/);
    return new Response(JSON.stringify({ template: {...template, revision_ref: "revision:5"} }));
  });
  await assert.rejects(readStrategyTemplate("template:threshold", "revision:4"), /revision did not match/);
  assert.equal(fetch.mock.callCount(), 1);
});
