import test from "node:test";
import assert from "node:assert/strict";
import { Validator, type Schema } from "@cfworker/json-schema";
import {createDraft} from "./draft.ts";
import {configurationDraft,replaceConfiguration,planFromConfiguration,planSchema,executionChoiceFromDocument,resolutionInputKey,applyResolution} from "./plan-document.ts";
test("form edits are a lens over the one ExecutionPlan JSON draft",()=>{
 const root=planFromConfiguration({schema_version:3,shared:{factors:[]},analyses:{backtest:{}},ui:{}});
 const draft=createDraft(root,2),view=configurationDraft(draft)!;
 const next=replaceConfiguration(draft,{...view,text:JSON.stringify({shared:{factors:[]},analyses:{backtest:{groups:[{id:"a"}]}}})});
 assert.equal(JSON.parse(next.text).run_spec.configuration.analyses.backtest.groups[0].id,"a");
 assert.deepEqual(JSON.parse(next.text).execution,root.execution);assert.equal(next.savedText,draft.savedText);
});
test("ExecutionPlan edits preserve multi-group paths, source identities, factors and combinations",()=>{
 const configuration={schema_version:3,shared:{factors:[{ref:"factor:v2:signal"}]},analyses:{backtest:{
  groups:[
   {id:"day",product_path_selection:{paths:["Product/Futures/Day"]},factor_candidate_refs:["factor:v2:signal"],factor_source_selections:[{manager_id:"internal",node_id:"node-a",bundle_id:"Local",member_id:"minute"}]},
   {id:"night",parentId:"day",product_path_selection:{paths:["Product/Futures/Night"]},factor_candidate_refs:["factor:v2:signal"],factor_source_selections:[{manager_id:"public",node_id:"node-b",bundle_id:"Tiger",member_id:"minute"}]},
  ],
  ls_configs:[{id:"spread",longGroupId:"day",shortGroupId:"night"}],
 }},ui:{}};
 const root=planFromConfiguration(configuration),draft=createDraft(root,4),view=configurationDraft(draft)!;
 const edited={...configuration,analyses:{backtest:{...configuration.analyses.backtest,groups:[...configuration.analyses.backtest.groups,{id:"review",product_path_selection:{paths:["Product/Futures/Review"]},factor_candidate_refs:["factor:v2:signal"]}]}}};
 const next=replaceConfiguration(draft,{...view,text:JSON.stringify(edited)});
 const saved=JSON.parse(next.text).run_spec.configuration;
 assert.deepEqual(saved.analyses.backtest.groups,edited.analyses.backtest.groups);
 assert.deepEqual(saved.analyses.backtest.ls_configs,configuration.analyses.backtest.ls_configs);
 assert.deepEqual(saved.analyses.backtest.groups.slice(0,2).map((item:any)=>item.factor_source_selections[0]),
  configuration.analyses.backtest.groups.map((item:any)=>item.factor_source_selections[0]));
 assert.deepEqual(saved.shared.factors,configuration.shared.factors);
});
test("editing configuration invalidates the old automatic target",()=>{
 const root=planFromConfiguration({shared:{},analyses:{backtest:{}},ui:{}});(root.execution as any).resolved={target:{node_id:"old"}};
 (root.execution as any).resolved_ref="old";
 const draft=createDraft(root,1),view=configurationDraft(draft)!;
 const next=replaceConfiguration(draft,{...view,text:JSON.stringify({shared:{},analyses:{backtest:{n:2}},ui:{}})});
 assert.equal(JSON.parse(next.text).execution.resolved,undefined);assert.equal(JSON.parse(next.text).execution.resolved_ref,undefined);
});

test("partial ExecutionPlan JSON edits keep the execution form renderable",()=>{
 for(const value of [{},{execution:{}},{execution:{bundles:null}},{execution:{bundles:'invalid'}},{execution:[]}]){
  const choice=executionChoiceFromDocument(value);
  assert.deepEqual(choice.bundles,[]); assert.equal(choice.resolved,undefined);
 }
});

test("resolution invalidates both displayed document fields and rejects an old response",()=>{
 const plan=planFromConfiguration({shared:{},analyses:{backtest:{}},ui:{}});
 (plan.execution as any).resolved={target:{node_id:'old'},inputs:[]};(plan.execution as any).resolved_ref='old';
 const draft=createDraft(plan,1),key=resolutionInputKey(plan);
 const pending=applyResolution(draft,key)!;
 assert.equal(JSON.parse(pending.text).execution.resolved,undefined);
 const changed={...pending,text:pending.text.replace('"manager_id": ""','"manager_id": "other"')};
 assert.equal(applyResolution(changed,key,{binding:{target:{node_id:'stale'}},binding_ref:'stale'}),changed);
 const resolved=applyResolution(pending,key,{binding:{target:{node_id:'current'}},binding_ref:'current'})!;
 assert.equal(JSON.parse(resolved.text).execution.resolved.target.node_id,'current');
 assert.equal(JSON.parse(resolved.text).execution.resolved_ref,'current');
});

test("re-resolving the saved binding with a different key order stays saved",()=>{
 const plan=planFromConfiguration({shared:{},analyses:{backtest:{}},ui:{}});
 (plan.execution as any).resolved={inputs:[],target:{service_id:'s',node_id:'n'}};
 (plan.execution as any).resolved_ref='same';
 const draft=createDraft(plan,1),key=resolutionInputKey(plan);
 const pending=applyResolution(draft,key)!;
 const resolved=applyResolution(pending,key,{binding:{target:{node_id:'n',service_id:'s'},inputs:[]},binding_ref:'same'})!;
 assert.equal(resolved.text,draft.savedText);
});

test("Manager initialization is explicit and never overwrites manual JSON choices",async()=>{
 const {initializeManagerChoice}=await import('./plan-document.ts');
 const value={mode:'auto' as const,manager_id:'',bundles:[{bundle_id:'CN',owner:'alice'}]};
 assert.equal(initializeManagerChoice(value,['local'],false),undefined);
 const selected=initializeManagerChoice(value,['local'],true)!;
 assert.equal(selected.manager_id,'local');assert.equal(selected.bundles,value.bundles);assert.equal(value.manager_id,'');
 assert.equal(initializeManagerChoice({...value,manager_id:'remote'},['local'],true),undefined);
 assert.equal(initializeManagerChoice({...value,target:{manager_id:'remote'}},['local'],true),undefined);
});

test("output selections are explicit and scoped to the registered test type", () => {
  const schema = planSchema({}, [
    {name: "backtest_orders", label: "订单账本", before_run: true, analyses: ["backtest"]},
    {name: "backtest_fills", label: "成交账本", before_run: true, analyses: ["backtest"]},
    {name: "factor_series_values", label: "因子序列数据", before_run: true, analyses: ["ic", "factor_evaluation"]},
    {name: "ic_full_result", label: "完整 IC 运行结果", before_run: true, analyses: ["ic"]},
    {name: "after_only", label: "事后生成", before_run: false, analyses: ["ic"]},
  ]);
  const validator = new Validator(schema as Schema, "7");
  const plan = planFromConfiguration({analyses: {backtest: {}}});
  const spec = plan.run_spec as Record<string, unknown>;
  assert.deepEqual(spec.output_requests, []);
  assert.equal(spec.retention_mode, "summary");
  const accepts = (analysis: string, requests: string[]) => validator.validate({
    ...plan, run_spec: {...spec, analyses: [analysis], output_requests: requests},
  }).valid;
  assert.equal(accepts("backtest", ["backtest_orders"]), true);
  assert.equal(accepts("backtest", ["backtest_orders", "backtest_fills"]), true);
  assert.equal(accepts("ic", []), true);
  assert.equal(accepts("ic", ["factor_series_values"]), true);
  assert.equal(accepts("ic", ["ic_full_result"]), true);
  assert.equal(accepts("backtest", ["ic_full_result"]), false);
  assert.equal(accepts("factor_evaluation", ["factor_series_values"]), true);
  assert.equal(accepts("factor_type_analysis", []), true);
  assert.equal(accepts("backtest", ["backtest_orders", "factor_series_values"]), false);
  assert.equal(accepts("backtest", ["backtest_orders", "backtest_orders"]), false);
  assert.equal(accepts("ic", ["after_only"]), false);
  assert.equal(accepts("factor_type_analysis", ["factor_series_values"]), false);
});


test("template writes distinguish authored changes from fresh resolution", async () => {
  const { hasUnsavedAuthoringChanges } = await import("./plan-document.ts");
  const plan = planFromConfiguration({ analyses: { backtest: {} } });
  const saved = createDraft(plan, 4);
  const resolved = applyResolution(saved, resolutionInputKey(plan), {
    binding: { target: { node_id: "local" }, inputs: [] }, binding_ref: "fresh",
  })!;
  assert.equal(hasUnsavedAuthoringChanges(resolved), false);
  assert.equal(hasUnsavedAuthoringChanges({ ...saved, text: "{" }), true);
  assert.equal(hasUnsavedAuthoringChanges({
    ...resolved, text: resolved.text.replace('"manager_id": ""', '"manager_id": "peer"'),
  }), true);
});
