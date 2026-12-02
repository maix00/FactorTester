/** Exercise the existing frontend model with real retained local Job artifacts. */
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {buildFactorModel, isResearchColumnResult, factorDatesAreCivil, factorIndicators} from '../../web/app/src/charts/factor-result.ts';
const inputs=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
const expected=JSON.parse(process.argv[3] || '{"groups":3,"series":9,"points":1}');
assert.ok(Object.values(expected).every(n=>Number.isInteger(n) && n>0));
assert.equal(inputs.length,expected.groups);
for (const input of inputs) {
  const model=buildFactorModel(input.result);
  assert.equal(model.series.length,expected.series);
  assert.equal(isResearchColumnResult(input),true);
  assert.equal(factorDatesAreCivil(model.series),true);
  const indicators=factorIndicators(model.series, d => Date.parse(d));
  assert.equal(indicators.length,expected.series);
  assert.ok(indicators.every(item=>item.points.length===expected.points && item.points.every(point=>Number.isFinite(point.value))));
}
console.log(JSON.stringify({status:'passed',model:'existing-factor-result',blocks:expected.groups,series:expected.groups*expected.series,civil_dates:true,non_bar:true,rendered_browser:false}));
