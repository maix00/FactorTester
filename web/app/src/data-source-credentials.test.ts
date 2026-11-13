import test from "node:test";
import assert from "node:assert/strict";
import {buildTigerCredentials, missingTigerCredentialFields, tigerCredentialModes} from "./data-source-credentials.ts";

const existingPaper = new Set(["paper"] as const);
const complete = {tiger_id:"dev-1",private_key:"  pem material  ",paper:"paper-1",live:"live-2"};
const addLive = {...complete,paper:""};

test("adding a live account preserves the existing paper credential", () => {
  assert.deepEqual(tigerCredentialModes(["paper","live"],addLive,existingPaper),["live"]);
  assert.deepEqual(buildTigerCredentials(["paper","live"],addLive,existingPaper),{
    live:{tiger_id:"dev-1",private_key:"  pem material  ",account:"live-2"},
  });
  assert.deepEqual(missingTigerCredentialFields(["paper","live"],addLive,existingPaper),[]);
});

test("leaving all existing accounts blank sends no credentials and preserves both", () => {
  const values={tiger_id:"",private_key:"",paper:"",live:""};
  assert.deepEqual(tigerCredentialModes(["paper","live"],values,new Set(["paper","live"])),[]);
  assert.deepEqual(buildTigerCredentials(["paper","live"],values,new Set(["paper","live"])),{});
  assert.deepEqual(missingTigerCredentialFields(["paper","live"],values,new Set(["paper","live"])),[]);
});

test("changing one existing account requires a complete replacement credential", () => {
  const values={tiger_id:"dev-1",private_key:"",paper:"paper-new",live:""};
  assert.deepEqual(tigerCredentialModes(["paper","live"],values,new Set(["paper","live"])),["paper"]);
  assert.deepEqual(missingTigerCredentialFields(["paper","live"],values,new Set(["paper","live"])),["private_key"]);
});

test("new sources require complete credentials for every selected mode", () => {
  assert.deepEqual(missingTigerCredentialFields(["paper","live"],{},new Set()),["tiger_id","private_key","paper","live"]);
  assert.deepEqual(buildTigerCredentials(["paper","live"],complete,new Set()),{
    paper:{tiger_id:"dev-1",private_key:"  pem material  ",account:"paper-1"},
    live:{tiger_id:"dev-1",private_key:"  pem material  ",account:"live-2"},
  });
});
