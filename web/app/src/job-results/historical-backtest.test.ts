import assert from "node:assert/strict";
import test from "node:test";
import { historicalBacktestOutputs } from "./historical-backtest.ts";

test("shows only retained historical curve and table JSON", () => {
  assert.deepEqual(historicalBacktestOutputs([
    "equity_curve_report", "equity_curve_data.json", "returns_over_time_data",
    "position_detail_data", "fee_detail_data.json", "order_detail_csv", "strategy_analysis_source",
  ]), {
    equity: "equity_curve_data.json",
    returns: "returns_over_time_data",
    tables: [
      { key: "position_detail", artifact: "position_detail_data" },
      { key: "fee_detail", artifact: "fee_detail_data.json" },
    ],
  });
});
