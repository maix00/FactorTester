import {applyResolution,resolutionInputKey} from './plan-document.ts';
import {parseDraft,type Draft,type JSONObject} from './draft.ts';

/** Agent edits have the same derived-binding invalidation as form edits. */
export function assistedPlanDraft(current:Draft,value:JSONObject):Draft {
  const old=parseDraft(current.text).value;
  const previous=old?.execution as JSONObject|undefined, next=value.execution as JSONObject|undefined;
  for(const key of ['resolved','resolved_ref']){
    if(next?.[key]!==undefined && JSON.stringify(next[key])!==JSON.stringify(previous?.[key]))throw Error('Execution resolution is read-only');
  }
  const draft={...current,text:JSON.stringify(value,null,2),source:'form' as const};
  return applyResolution(draft,resolutionInputKey(value))!;
}
