import assert from "node:assert/strict";
import { test } from "node:test";
import { hasNautilusReportFiles, nativeReportDownloads } from "./nautilus-report.ts";

test("a retained native ledger remains visible after the receipt is removed", () => {
  for (const name of ["positions.csv.gz", "account.csv", "resting_prices.csv", "fills.csv.gz", "turnover.csv"]) {
    assert.equal(hasNautilusReportFiles([name], { engine: "nautilus_trader" }), true, name);
    assert.equal(hasNautilusReportFiles([name], { reports: { engine: "nautilus_trader" } }), true, name);
  }
  assert.deepEqual(nativeReportDownloads(["positions.csv.gz", "account.csv"]), [
    { name: "positions.csv.gz", label: "nautilusReport.positions" },
    { name: "account.csv", label: "nautilusReport.account" },
  ]);
});

test("shared ledger filenames alone do not identify a native Job", () => {
  const names = ["positions.csv", "account.csv", "fills.csv"];
  assert.equal(hasNautilusReportFiles(names, null), false);
  assert.equal(hasNautilusReportFiles(names, { engine: "historical" }), false);
  assert.equal(hasNautilusReportFiles(["unexpected.json"], { engine: "nautilus_trader" }), false);
});
