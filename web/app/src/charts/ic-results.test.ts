import assert from "node:assert/strict";
import test from "node:test";
import { icHistogram, icSeries, icTimePoints, retainedICProjections } from "./ic-results.ts";

test("IC projections follow server order and require a retained source artifact", () => {
  const series = { key: "series", order: 20, label: "Series", source_artifacts: ["series"] };
  const summary = { key: "summary", order: 10, label: "Summary", source_artifacts: ["summary", "statistics"] };
  const decay = { key: "decay", order: 30, label: "Decay", source_artifacts: ["decay"] };
  assert.deepEqual(
    retainedICProjections([{ result_tabs: [series, summary, decay, series] }], ["series", "statistics"])
      .map(item => [item.key, item.sources]),
    [["summary", ["statistics"]], ["series", ["series"]]],
  );
});

test("IC series preserves missing values and includes both histogram endpoints", () => {
  const [series] = icSeries({ series: [
    { label: "rank", timestamps: ["2026-01-02", null, "2026-01-01"], values: [0, -1, null] },
    { label: "invalid", timestamps: ["2026-01-01"], values: [] },
  ] });
  assert.deepEqual(icTimePoints(series), [
    { time: Date.parse("2026-01-01") / 1000 },
    { time: Date.parse("2026-01-02") / 1000, value: 0 },
  ]);
  const bins = icHistogram([-1, 0, 1, null, Number.NaN, 2]);
  assert.equal(bins[0], 1);
  assert.equal(bins[10], 1);
  assert.equal(bins[19], 1);
  assert.equal(bins.reduce((a, b) => a + b), 3);
});
