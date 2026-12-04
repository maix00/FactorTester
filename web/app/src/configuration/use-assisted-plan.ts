import {useLayoutEffect,useRef} from 'react';
import {assistedPageDocuments,type PageAdapter} from '../assisted-page-documents.ts';
import {assistedPlanDraft} from './assisted-plan.ts';
import validator from './validator.ts';
import {parseDraft,type Draft,type JSONObject} from './draft.ts';

/** Publish the same plan/schema the form edits; background applies stage until focus. */
export function useAssistedPlan(id:string,active:boolean,workspaceID:string,draft:Draft|null,schema:JSONObject|null,
                                setDraft:(update:(current:Draft|null)=>Draft|null)=>void):void {
  const latest=useRef({draft,schema,setDraft});latest.current={draft,schema,setDraft};
  const ready=!!draft && !!parseDraft(draft.text).value && !!schema && !!workspaceID;
  useLayoutEffect(()=>{
    if(!ready)return;
    const adapter:PageAdapter={
      read:()=>parseDraft(latest.current.draft?.text||'{}').value||{},
      validate:value=>{const schema=latest.current.schema;if(!schema||!validator.isValid(schema,value,schema))throw Error('Invalid execution plan');if(latest.current.draft)assistedPlanDraft(latest.current.draft,value);},
      write:value=>latest.current.setDraft(current=>current?assistedPlanDraft(current,value):current),
    };
    assistedPageDocuments.register({tab_id:id,kind:'test_configuration',assistance:{schema_version:1,page_kind:'test_configuration',
      view:{workspace_id:workspaceID},navigation:{schema_version:1,root_id:'plan',nodes:{plan:{id:'plan',kind:'execution_plan',children:[]}}},
      document_schema:latest.current.schema!,document:adapter.read(),revision:0}},adapter,active);
    return()=>assistedPageDocuments.close(id);
  },[id,ready,workspaceID]);
  useLayoutEffect(()=>{
    const value=draft && parseDraft(draft.text).value;
    if(value && schema)assistedPageDocuments.update(id,value,schema,{workspace_id:workspaceID});
  },[id,draft?.text,schema,workspaceID]);
  useLayoutEffect(()=>{assistedPageDocuments.activate(id,active);},[id,active]);
}
