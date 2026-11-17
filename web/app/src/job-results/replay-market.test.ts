import test from "node:test";
import assert from "node:assert/strict";
import { fillTimeKey, readReplayBars, replayMarketSeries } from "./replay-market.ts";

const hash = "a".repeat(64);
const first = { artifact: "market_bars-0000.csv.gz", instrument_id: "T2403.CFFEX", count: 2 };
const second = { artifact: "market_bars-0001.csv.gz", instrument_id: "T2406.CFFEX", count: 3 };
const manifest = { schema_version: 1, clock: "ts_init", timestamp_unit: "ns", market_inputs_sha256: hash,
  series: [first, second] };

test("replay charts only accept available report files and the frozen market hash", () => {
  assert.deepEqual(replayMarketSeries(manifest, [second.artifact], hash), [second]);
  assert.throws(() => replayMarketSeries(manifest, [second.artifact], "b".repeat(64)), /manifest_invalid/);
  assert.throws(() => replayMarketSeries({ ...manifest, series: [{ ...first, artifact: "../report.csv.gz" }] }, []), /manifest_invalid/);
});

const header = "ts_init,ts_event,open,high,low,close,volume\n";
const row = "1704067200000000001,1704067190000000000,100.01,100.02,100,100.01,15\n";
async function bars(text: string, count: number) {
  const stream = new Blob([text]).stream();
  const results = [];
  for await (const bar of readReplayBars(stream, count)) results.push(bar);
  return results;
}

test("chart ordering uses availability time and nanosecond markers are not snapped to nearby bars", async () => {
  const [bar] = await bars(header + row, 1);
  assert.equal(bar.availableNs, "1704067200000000001");
  assert.equal(bar.timestamp, 1704067200000);
  assert.equal(bar.open, 100.01);
  assert.equal(fillTimeKey("2024-01-01 00:00:00.000000001+00:00"), bar.availableNs);
  assert.notEqual(fillTimeKey("2024-01-01T00:00:00Z"), bar.availableNs);
  await assert.rejects(bars(header + row, 2), /count_mismatch/);
  await assert.rejects(bars(header + row + row, 2), /bar_invalid/);
});
