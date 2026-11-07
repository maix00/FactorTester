import test from "node:test";
import assert from "node:assert/strict";
import { formulaPreviewPayload, scheduleFormulaPreview, type FormulaPreviewState } from "./formula-preview.ts";
import type { JSONObject } from "./configuration/draft.ts";

const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

test("formula preview preserves source identity, values, and the legacy nested-definition option", () => {
  const factor: JSONObject = {
    math_expr: String.raw`x=\textcolor{red}{N}`,
    source: "custom",
    owner_username: "alice",
    family_formula_fingerprint: "version-1",
  };
  const parameterValues: JSONObject = { N: 20, nested: { ref: "factor:v2:child" } };
  assert.deepEqual(formulaPreviewPayload(factor, parameterValues), {
    factor,
    parameter_values: parameterValues,
    include_nested_definitions: false,
  });
});

test("formula preview waits for the debounce interval and reports the returned formula", async () => {
  const states: FormulaPreviewState[] = [];
  let calls = 0;
  const cancel = scheduleFormulaPreview(
    { math_expr: "x" }, { N: 5 },
    async (payload, signal) => {
      calls += 1;
      assert.equal(signal.aborted, false);
      assert.equal(payload.parameter_values.N, 5);
      return "x=5";
    },
    (state) => states.push(state),
    10,
  );
  assert.deepEqual(states, []);
  await wait(25);
  cancel();
  assert.equal(calls, 1);
  assert.deepEqual(states, [{ status: "loading" }, { status: "ready", latex: "x=5" }]);
});

test("cancelled preview cannot overwrite a newer editor state", async () => {
  const states: FormulaPreviewState[] = [];
  let finish!: (latex: string) => void;
  let signal: AbortSignal | undefined;
  const cancel = scheduleFormulaPreview(
    { math_expr: "old" }, {},
    (_payload, requestSignal) => {
      signal = requestSignal;
      return new Promise((resolve) => { finish = resolve; });
    },
    (state) => states.push(state),
    0,
  );
  await wait(5);
  cancel();
  finish("stale");
  await wait(0);
  assert.equal(signal?.aborted, true);
  assert.deepEqual(states, [{ status: "loading" }]);
});

test("formula preview turns request failures into a recoverable error state", async () => {
  const states: FormulaPreviewState[] = [];
  const cancel = scheduleFormulaPreview(
    { math_expr: "x" }, {},
    async () => { throw new Error("request failed"); },
    (state) => states.push(state),
    0,
  );
  await wait(5);
  cancel();
  assert.deepEqual(states, [{ status: "loading" }, { status: "error" }]);
});
