import assert from "node:assert/strict";
import test from "node:test";
import { seedFactorTestPlan } from "./factor-test-entry.ts";

const ref = `factor:v2:${"a".repeat(43)}`;
const emptyPlan = JSON.stringify({
  plan_version: 2,
  run_spec: { analyses: ["backtest"], configuration: { shared: { factors: [{ ref }] }, analyses: {}, ui: {} } },
  execution: { mode: "auto", manager_id: "", bundles: [] },
});

test("factor test entry seeds IC defaults and keeps the exact frozen factor ref", () => {
  const seeded = JSON.parse(seedFactorTestPlan(emptyPlan, ref, { methods: ["rank"], entry_delay_bars: 0 }) || "{}");
  assert.deepEqual(seeded.run_spec.analyses, ["ic"]);
  assert.equal(seeded.run_spec.configuration.analyses.ic.schema_version, 2);
  assert.equal(seeded.run_spec.configuration.analyses.ic.configuration_groups[0].factor_ref, ref);
  assert.deepEqual(seeded.run_spec.configuration.analyses.ic.configuration_groups[0].methods, ["rank"]);
  assert.deepEqual(seeded.run_spec.configuration.shared.factors, [{ ref }]);
});

test("factor test entry does not alter an existing configuration or an unregistered factor", () => {
  const existing = emptyPlan.replace('"analyses":{}', '"analyses":{"ic":{"configuration_groups":[]}}');
  assert.equal(seedFactorTestPlan(existing, ref), null);
  assert.equal(seedFactorTestPlan(emptyPlan, `factor:v2:${"b".repeat(43)}`), null);
});
