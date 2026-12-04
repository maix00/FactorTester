import test from "node:test";
import assert from "node:assert/strict";
import { readRestingPrices, MAX_CHART_PRICE_LINES } from "./replay-resting-prices.ts";

const header = "client_order_id,instrument_id,strategy_id,side,start_ns,end_ns,price,leaves_qty\n";
test("resting price overlays retain only intersecting native intervals for the selected instrument", async () => {
  const stream = new Blob([header +
    "A,T2403.CFFEX,One,BUY,10000000,120000000,102.940,2\n" +
    "A,T2403.CFFEX,One,BUY,120000000,190000000,102.930,2\n" +
    "B,T2406.CFFEX,One,SELL,10000000,190000000,105,1\n" +
    "C,T2403.CFFEX,Two,BUY,10000000,190000000,101,1\n"]).stream();
  assert.deepEqual(await readRestingPrices(stream, {
    instrument: "T2403.CFFEX", query: "one", start: 100000000n, end: 150000000n,
  }), {
    lines: [{ from: 100, to: 120, price: 102.94, side: "BUY" }, { from: 120, to: 150, price: 102.93, side: "BUY" }],
    matches: 2,
  });
});

test("dense pages retain a bounded number of segments and report the full match count", async () => {
  const n = MAX_CHART_PRICE_LINES + 2;
  const stream = new Blob([header + "A,T,S,BUY,10000000,190000000,102.94,2\n".repeat(n)]).stream();
  const result = await readRestingPrices(stream, { instrument: "T", query: "", start: 0n, end: 200000000n });
  assert.equal(result.lines.length, MAX_CHART_PRICE_LINES);
  assert.equal(result.matches, n);
});
