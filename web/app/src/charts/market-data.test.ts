import test from "node:test";
import assert from "node:assert/strict";
import { barsOf, timestampOf } from "./market-data.ts";

test("market timestamps normalize seconds, milliseconds, microseconds, nanoseconds, and dates", () => {
  const milliseconds = Date.UTC(2024, 0, 1);
  assert.equal(timestampOf(milliseconds / 1000), milliseconds);
  assert.equal(timestampOf(milliseconds), milliseconds);
  assert.equal(timestampOf(milliseconds * 1000), milliseconds);
  assert.equal(timestampOf(milliseconds * 1_000_000), milliseconds);
  assert.equal(timestampOf("2024-01-01T00:00:00Z"), milliseconds);
  assert.ok(Number.isNaN(timestampOf("not-a-date")));
});

test("market bar parser sorts rows and preserves optional volume and open interest", () => {
  const bars = barsOf({ rows: [
    { DATETIME: "2024-01-02T00:00:00Z", O: 2, H: 3, L: 1, C: 2.5, VOL: "", OI: "bad" },
    [1704067200000, 1, 2, 0.5, 1.5, 12, 30],
    { timestamp: "bad", open: 1, high: 2, low: 0, close: 1 },
    { timestamp: 1704153600000, open: 1, high: Infinity, low: 0, close: 1 },
  ] });

  assert.deepEqual(bars, [
    {
      timestamp: 1704067200000,
      open: 1, high: 2, low: 0.5, close: 1.5,
      volume: 12, openInterest: 30,
    },
    {
      timestamp: 1704153600000,
      open: 2, high: 3, low: 1, close: 2.5,
      volume: null, openInterest: null,
    },
  ]);
});
