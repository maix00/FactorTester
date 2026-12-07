import test from "node:test";
import assert from "node:assert/strict";
import { executionLedgerFiles, executionLedgerRows, ledgerTimestamp } from "./execution-ledger.ts";

function stream(...parts: string[]): ReadableStream<Uint8Array<ArrayBuffer>> {
  return new ReadableStream({ start(controller) {
    for (const part of parts) controller.enqueue(new TextEncoder().encode(part));
    controller.close();
  } });
}

async function collect<T>(rows: AsyncIterable<T>): Promise<T[]> {
  const values: T[] = [];
  for await (const row of rows) values.push(row);
  return values;
}

test("native fill ledgers preserve decimal prices, repeated order IDs and quoted CSV across chunks", async () => {
  const header = "client_order_id,instrument_id,strategy_id,account_id,last_px,last_qty,ts_event,trade_id,commission\r";
  const source = stream(header, '\nA,TL2412.CFFEX,S1,RATES-001,107.00000000001,2,1704067200000000000,T1,"a\n', 'b ""c"""\r',
    '\nA,TL2412.CFFEX,S1,RATES-001,107.005,1,1704067200000000001,T2,"a,b"\nAB,T2412.CFFEX,S2,RATES-002,1,1,0,T3,');
  const rows = await collect(executionLedgerRows(source, "fills", { query: "rates-001", order: "A" }));
  assert.deepEqual(rows.map(row => [row.index, row.client_order_id, row.trade_id, row.price, row.quantity]), [
    [0, "A", "T1", "107.00000000001", "2"], [1, "A", "T2", "107.005", "1"],
  ]);
  assert.equal(ledgerTimestamp(rows[0].timestamp), "2024-01-01T00:00:00.000000000Z");
  assert.equal(ledgerTimestamp(rows[1].timestamp), "2024-01-01T00:00:00.000000001Z");
});

test("gzip orders stream with the same projection; header-only and pandas-empty ledgers are valid", async () => {
  const csv = stream("client_order_id,instrument_id,quantity,filled_qty,status,ts_init\nA,T.TEST,2,1,PARTIALLY_FILLED,2024-01-01T00:00:00Z\n");
  const gzip = csv.pipeThrough(new CompressionStream("gzip"));
  const [row] = await collect(executionLedgerRows(gzip, "orders", { query: "" }, true));
  assert.equal(row.status, "PARTIALLY_FILLED");
  assert.equal(row.filled_qty, "1");
  assert.deepEqual(await collect(executionLedgerRows(stream('""\n'), "fills", { query: "" })), []);
  assert.deepEqual(executionLedgerFiles(["fills.csv.gz", "orders.csv", "other.csv"]), { orders: "orders.csv", fills: "fills.csv.gz" });
});

test("leaving early cancels artifact reads; malformed or oversized records fail explicitly", async () => {
  let cancelled = false;
  const source = new ReadableStream<Uint8Array<ArrayBuffer>>({
    start(controller) { controller.enqueue(new TextEncoder().encode("client_order_id,instrument_id\nA,T.CFFEX\n")); },
    cancel() { cancelled = true; },
  });
  for await (const row of executionLedgerRows(source, "orders", { query: "" })) {
    assert.equal(row.client_order_id, "A");
    break;
  }
  await new Promise(resolve => setTimeout(resolve, 0));
  assert.equal(cancelled, true);
  await assert.rejects(collect(executionLedgerRows(stream('client_order_id,instrument_id\nA,"T'), "orders", { query: "" })), /invalid_csv/);
  await assert.rejects(collect(executionLedgerRows(stream('client_order_id,instrument_id\nA,' + "x".repeat(256 * 1024)), "orders", { query: "" })), /record_too_large/);
});

test("forward paging yields after one lookahead and reuses the open stream", async () => {
  const { LedgerPager } = await import("./ledger-pages.ts");
  let opens = 0, read = 0, closed = false;
  const pager = new LedgerPager(async function* () {
    opens++;
    try { for (let index = 0; index < 150; index++) { read++; yield { index }; } }
    finally { closed = true; }
  });
  assert.equal((await pager.get(1)).rows.length, 25);
  assert.equal(read, 26);
  assert.equal((await pager.get(2)).rows[0].index, 25);
  assert.equal(read, 51);
  assert.equal((await pager.get(1)).rows[0].index, 0);
  assert.equal(opens, 1);
  assert.equal((await pager.get(6)).hasMore, false);
  assert.equal(read, 150);
  assert.equal((await pager.get(1)).rows[0].index, 0);
  assert.equal(opens, 2);
  closed = false;
  await pager.close();
  assert.equal(closed, true);
});

test("native lifecycle events preserve per-order sequence at the same timestamp and retain rejection reasons", async () => {
  const header = "client_order_id,sequence,type,ts_event,instrument_id,reason\n";
  const rows = await collect(executionLedgerRows(stream(header,
    'A,0,OrderSubmitted,1704067200000000000,TL.CFFEX,\n',
    'A,1,OrderRejected,1704067200000000000,TL.CFFEX,"Price, invalid"\n',
    'A2,0,OrderRejected,1704067200000000000,TL.CFFEX,Other\n',
  ), "events", { query: "", order: "A" }));
  assert.deepEqual(rows.map(row => [row.sequence, row.event_type, row.reason]), [
    ["0", "OrderSubmitted", undefined], ["1", "OrderRejected", "Price, invalid"],
  ]);
  const searched = await collect(executionLedgerRows(stream(header,
    'A,0,OrderSubmitted,1704067200000000000,TL.CFFEX,\n',
    'A2,0,OrderRejected,1704067200000000000,TL.CFFEX,Other\n',
  ), "events", { query: "rejected" }));
  assert.deepEqual(searched.map(row => row.client_order_id), ["A2"]);
  assert.deepEqual(executionLedgerFiles(["order_events.csv.gz"]), { events: "order_events.csv.gz" });
});
