import assert from "node:assert/strict";
import test from "node:test";
import { supplementalJobPageArgs, partitionJobArtifacts, jobURL, jobDetailOf, runSpecURL, progressPercent, terminalStatus, isLocalJob } from "./job-model.ts";
test("only a job explicitly owned by this Manager can use local restore", () => {
 assert.equal(isLocalJob({job_id:"a",origin_server_id:"local",server_id:"remote"},"local"),true);
 assert.equal(isLocalJob({job_id:"a",origin_server_id:"remote",server_id:"local"},"local"),false);
 assert.equal(isLocalJob({job_id:"a",server_id:"remote"},"local"),false);
 assert.equal(isLocalJob({job_id:"a"},"local"),false);
 assert.equal(isLocalJob({job_id:"a",server_id:"local"},""),false);
});
test("job reads retain execution route identity and never invent progress", () => {
  const url = jobURL({ job_id: "a/b", server_id: "remote", service_port: 8000 }, "/stream");
  assert.equal(url, "/api/jobs/a%2Fb/stream?server_id=remote&port=8000");
  assert.equal(progressPercent(null, "running"), undefined);
  assert.equal(progressPercent({ percent: 64 }), 64);
  assert.equal(progressPercent({ completed: 1, total: 4 }), 25);
  assert.equal(progressPercent(null, "succeeded"), 100);
  assert.equal(terminalStatus("paused"), false);
});

test("Manager job envelope uses canonical inner Job fields without losing task metadata", () => {
 const plan = { kind: "nautilus_strategy_family" };
 const actual = jobDetailOf({
   task_detail: {
     job: { job_id: "j", status: "failed", run_spec_hash: "frozen" },
     progress: { phase: "complete" },
     results: { summary: { count: 0 }, error: { message: "Node disconnected" } },
   },
   status: "running", result_summary: { count: 7 }, execution_plan: plan,
 });
 assert.equal(actual.status, "failed");
 assert.equal(actual.run_spec_hash, "frozen");
 assert.deepEqual(actual.result_summary, { count: 0 });
 assert.equal(actual.error.message, "Node disconnected");
 assert.equal(actual.progress.phase, "complete");
 assert.equal(actual.execution_plan, plan);
});

test("RunSpec reads use the manager frozen reference and retain server scope", () => {
 const hash="a".repeat(64);assert.equal(runSpecURL("sha256:"+hash,"remote"),`/api/run-specs/${hash}?server_id=remote`);assert.throws(() => runSpecURL("../../configuration"));
});

test("retained inputs and outputs stay distinct across Manager manifests", () => {
 const rows=[{name:"source.py",role:"input"},{name:"spec.json",artifact_role:"input"},{name:"legacy.py"},{name:"tearsheet.html"},{name:"deleted.csv",state:"deleted"}];
 const actual=partitionJobArtifacts(rows,[{name:"legacy.py"}]);
 assert.deepEqual(actual.inputs.map(item=>item.name),["source.py","spec.json","legacy.py"]);
 assert.deepEqual(actual.outputs.map(item=>item.name),["tearsheet.html"]);
 assert.equal(actual.inputs[0],rows[0]);
});

test("supplemental tasks use their own listener and preserve the source Manager", () => {
  const parent = { job_id: "parent", server_id: "peer", service_port: 8001, execution_node_id: "worker" };
  assert.deepEqual(supplementalJobPageArgs(parent, { job_id: "child", port: 0 }), {
    jobId: "child", serverId: "peer",
  });
  assert.deepEqual(supplementalJobPageArgs(parent, { job_id: "child", port: 8002 }), {
    jobId: "child", serverId: "peer", servicePort: 8002,
  });
});
