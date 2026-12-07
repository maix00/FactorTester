import assert from "node:assert/strict";
import test from "node:test";
import { replaceVenueBalances } from "./venue-draft.ts";

test("native balances replace obsolete globals after every venue is explicit", () => {
  const rows = [
    { name: "CFFEX", starting_balance: "600", currency: "CNY", base_currency: "CNY", native_config: { fee_model: { type: "zero" } } },
    { name: "SHFE", starting_balance: "400" },
  ];
  const settings = { initial_capital_major: "1000", base_currency: "CNY", factor_mode: "incremental" };
  const first = replaceVenueBalances(rows, 0, ["700 CNY"], settings);
  assert.deepEqual(first.settings, settings);
  assert.deepEqual(first.venues[0], { name: "CFFEX", starting_balances: ["700 CNY"], native_config: rows[0].native_config });
  assert.equal(first.venues[1], rows[1]);

  const second = replaceVenueBalances(first.venues, 1, ["400 CNY"], first.settings);
  assert.deepEqual(second.settings, { factor_mode: "incremental" });
  assert.deepEqual(second.venues[1], { name: "SHFE", starting_balances: ["400 CNY"] });
  assert.equal(rows[0].starting_balance, "600");
});
