import assert from 'node:assert/strict';
import test from 'node:test';
import {assistedPlanDraft} from './assisted-plan.ts';
import {createDraft} from './draft.ts';
test('assisted plan never rewrites resolved target and invalidates its old binding without saving',()=>{
  const value={execution:{mode:'auto',resolved:{target:'node-a'},resolved_ref:'bound'},run_spec:{configuration:{window:3}}};
  const current=createDraft(value,7);
  const next=assistedPlanDraft(current,{...value,run_spec:{configuration:{window:5}}});
  assert.equal(JSON.parse(next.text).execution.resolved,undefined);
  assert.equal(JSON.parse(next.text).execution.resolved_ref,undefined);
  assert.equal(next.savedText,current.savedText);assert.equal(next.revision,7);
  assert.throws(()=>assistedPlanDraft(current,{...value,execution:{...value.execution,resolved_ref:'forged'}}),/read-only/);
});
