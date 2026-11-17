import assert from "node:assert/strict";
import test from "node:test";
import { historicalEquityArtifact, historicalEquitySeries } from "./historical-equity.ts";

test("selects the retained historical equity data without substituting a report", () => {
  assert.equal(historicalEquityArtifact(["equity_curve_report"]), undefined);
  assert.equal(historicalEquityArtifact(["equity_curve_data.json"]), "equity_curve_data.json");
  assert.equal(historicalEquityArtifact(["equity_curve_data.json", "equity_curve_data"]), "equity_curve_data");
});

test("plots retained drawdown values and preserves whitespace points", () => {
  const timestamps = ["2025-02-05T01:30Z", "2025-02-05T02:00Z", "2025-02-05T02:30Z"];
  const series = { series: [
    { label: "T.CFE", currency: "CNY", timestamps, values: [100, 97, 99], drawdown: [0, null, -0.01] },
    { label: "TL.CFE", timestamps, values: [100, 97, 99] },
  ] };
  const [drawdown] = historicalEquitySeries(series, "drawdown");
  assert.equal(historicalEquitySeries(series, "drawdown").length, 1);
  assert.equal(drawdown.currency, "CNY");
  assert.deepEqual(drawdown.points.map(point => point.value), [0, undefined, -0.01]);
  assert.deepEqual(historicalEquitySeries(series, "max_drawdown"), []);
});
