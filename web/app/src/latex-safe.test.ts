import assert from "node:assert/strict";
import test from "node:test";
import { latexSafe } from "./latex-safe.ts";

test("CJK labels are wrapped without disturbing existing text groups", () => {
  assert.equal(latexSafe(String.raw`x+持有期+\text{已有中文}`), String.raw`x+\text{持有期}+\text{已有中文}`);
  assert.equal(latexSafe(String.raw`\textcolor{red}{持有期}`), String.raw`\textcolor{red}{\text{持有期}}`);
});

test("bare factor parameter dollars are escaped once", () => {
  assert.equal(latexSafe("$F+$Rev"), String.raw`\$F+\$Rev`);
  assert.equal(latexSafe(String.raw`\$F`), String.raw`\$F`);
});
