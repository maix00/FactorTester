import assert from "node:assert/strict";
import test from "node:test";
import { readReplaySignals, replaySignalLayout } from "./replay-signals.ts";

const manifest = {
  schema_version: 1, encoding: "jsonl+gzip", timestamp_unit: "ns", layout: "output-major, then product-major",
  file: { name: "factor_series.jsonl.gz" }, rows: 5, output_count: 2, products: ["TL", "T"],
  strategy_outputs: { strategy: { products: ["T"], roles: { signal: { slot: 1, factor_ref: "factor:v2:test" } } } },
  execution_routes: [
    { product: "T", instrument_id: "T-OLD", available_at_ns: "1704067200000000000" },
    { product: "T", instrument_id: "T-NEW", available_at_ns: "1704067260000000001" },
  ],
};

const data = [
  '{"timestamp_ns":1704067190000000000,"available_at_ns":1704067200000000001,"values":[1,2,3,4],"freshness":[1,1,1,1]}',
  '{"timestamp_ns":1704067220000000000,"available_at_ns":1704067230000000001,"values":[1,2,3,4],"freshness":[1,1,1,0]}',
  '{"timestamp_ns":1704067250000000000,"available_at_ns":1704067260000000000,"values":[1,2,3,5],"freshness":[1,1,1,1]}',
  '{"timestamp_ns":1704067250000000000,"available_at_ns":1704067260000000001,"values":[1,2,3,null],"freshness":[1,1,1,1]}',
  '{"timestamp_ns":1704067310000000000,"available_at_ns":1704067320000000001,"values":[1,2,3,6],"freshness":[1,1,1,1]}',
].join("\n");

async function points(text = data, instrument?: string) {
  const layout = replaySignalLayout(manifest);
  const choice = layout.choices[0];
  const window = instrument ? { instrument, start: 1704067200000000000n, end: 1704067400000000000n } : undefined;
  const result = [];
  for await (const point of readReplaySignals(new Blob([text.slice(0, 132), text.slice(132)]).stream(), layout, choice, window)) {
    result.push(point);
  }
  return result;
}

test("native publication columns use frozen slots, skip stale cells and preserve fresh nulls", async () => {
  assert.equal(replaySignalLayout(manifest).choices[0].index, 3);
  assert.deepEqual((await points()).map(point => point.value), [4, 5, null, 6]);
  assert.throws(() => replaySignalLayout({ ...manifest, products: ["T", "T"] }), /manifest_invalid/);
  await assert.rejects(points(data.split("\n")[0]), /count_mismatch/);
});

test("overlay uses exact publication time and only the contract active at each publication", async () => {
  assert.deepEqual(await points(data, "T-OLD"), [
    { timestamp: 1704067201000, value: 4 },
    { timestamp: 1704067260000, value: 5 },
    { timestamp: 1704067261000, value: null },
  ]);
  assert.deepEqual(await points(data, "T-NEW"), [
    { timestamp: 1704067261000, value: null },
    { timestamp: 1704067321000, value: 6 },
  ]);
});
