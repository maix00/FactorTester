// Exercise the unmodified client model with an actual saved HTTP submission.
// This is a client-model check, not browser rendering or authentication.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const root = path.resolve(__dirname, "../..");
global.window = {};
vm.runInThisContext(fs.readFileSync(path.join(root,
  "server/manager/web/workbench/run-batch/model.js"), "utf8"));
const model = window.FTTestRunBatchModel;
const value = JSON.parse(fs.readFileSync(process.argv[2], "utf8")).body;
const hash = value.run.run_spec_hash;
const item = {groupID: "screening", groupLabel: "研究筛选", previewRunSpecHash: hash};
model.recordSubmission(item, value);
assert.equal(item.runSpecHash, hash);
assert.equal(item.runID, value.run_id);
assert.equal(item.jobID, value.jobs[0].job_id);
assert.equal(model.previewRecord(value), null); // Never invent a partial RunSpec.
assert.throws(() => model.assertPreviewMatch({previewRunSpecHash: "0".repeat(64)}, value));
console.log(JSON.stringify({legacyModelAccepted: true, runID: item.runID,
  jobID: item.jobID, runSpecHash: hash, fullSpecRequiresOwnerRead: true}));
