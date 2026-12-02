/** Exercise the existing frontend model with real retained local Job artifacts. */
import fs from 'node:fs';
import assert from 'node:assert/strict';
import {buildFactorModel, isResearchColumnResult, factorDatesAreCivil, factorIndicators} from '../../web/app/src/charts/factor-result.ts';
const inputs=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
assert.equal(inputs.length,3);
for (const input of inputs) {
  const model=buildFactorModel(input.result);
  assert.equal(model.series.length,9);
  assert.equal(isResearchColumnResult(input),true);
  assert.equal(factorDatesAreCivil(model.series),true);
  const indicators=factorIndicators(model.series, d => Date.parse(d));
  assert.equal(indicators.length,9);
  assert.ok(indicators.every(item=>item.points.length===1 && Number.isFinite(item.points[0].value)));
}
console.log(JSON.stringify({status:'passed',model:'existing-factor-result',blocks:3,series:27,civil_dates:true,non_bar:true,rendered_browser:false}));
