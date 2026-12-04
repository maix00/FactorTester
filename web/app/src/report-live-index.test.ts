import assert from "node:assert/strict";
import test from "node:test";
import {ReportLiveIndex,reportIndexRevision} from "./report-live-index.ts";

test("unchanged index does not redraw; revision changes reconcile without chapter I/O",async()=>{
  let value={generation:1,chapters:[{component_id:"a"}]}, reads=0;
  const draws:unknown[]=[];
  const live=new ReportLiveIndex(async()=>{reads++;return value;},reportIndexRevision,v=>{draws.push(v);},e=>{throw e;});
  await live.refresh();await live.refresh();assert.equal(draws.length,1);assert.equal(reads,2);
  value={generation:2,chapters:[{component_id:"a"}]};await live.refresh();assert.equal(draws.length,2);
  live.dispose();await live.refresh();assert.equal(reads,3);
});
test("parked pages and late responses cannot update UI; activation retries",async()=>{
  let done!:(value:{generation:number;chapters:[]})=>void, reads=0,draws=0;
  const live=new ReportLiveIndex(()=>{reads++;return new Promise<{generation:number;chapters:[]}>(resolve=>{done=resolve;});},reportIndexRevision,()=>{draws++;},e=>{throw e;});
  const first=live.refresh();const duplicate=live.refresh();assert.equal(reads,1);
  live.setActive(false);done({generation:1,chapters:[]});await Promise.all([first,duplicate]);
  await live.refresh();assert.equal(draws,0);assert.equal(reads,1);
  live.setActive(true);const next=live.refresh();done({generation:1,chapters:[]});await next;assert.equal(draws,1);
  const pending=live.refresh();live.dispose();done({generation:2,chapters:[]});await pending;assert.equal(draws,1);
});
test("failed read or reconciliation retries the same revision and preserves abort",async()=>{
  let draws=0, errors=0,reads=0,signal:AbortSignal|undefined;
  const live=new ReportLiveIndex(async s=>{signal=s;reads++;if(reads===1)throw Error("offline");return {generation:1,chapters:[]};},reportIndexRevision,()=>{draws++;if(draws===1)throw Error("render failed");},()=>{errors++;});
  await live.refresh();await live.refresh();await live.refresh();await live.refresh();
  assert.equal(errors,2);assert.equal(draws,2);assert.equal(reads,4);
  live.dispose();assert.equal(signal?.aborted,true);
});
