import {familyConfigurationKey} from './catalog-search.ts';
type Row=Record<string,any>;
/** Adapt presentation rows only. Values and frozen nested records stay intact. */
export function factorParameterValues(value:unknown):Row {
 if(Array.isArray(value))return Object.fromEntries(value.filter(row=>row&&typeof row.alias==='string').map(row=>[row.alias,Object.prototype.hasOwnProperty.call(row,'value_ref')?row.value_ref:row.value]));
 return value&&typeof value==='object'?{...value}:{};
}
export function parameterDefaults(definitions:Row[]):Row {
 return Object.fromEntries(definitions.filter(row=>row.alias&&row.default_value!==null&&row.default_value!==undefined).map(row=>[row.alias,row.default_value]));
}
export function factorSourceKey(factor:Row):string {
 const alias=String(factor.factor_family_alias||factor.family_alias||factor.identity?.family_alias||'');
 const rawOwner=String(factor.family_owner_username||factor.factor_owner_ref||factor.owner_username||'').replace(/^principal:/,'');
 return familyConfigurationKey({factor_family_alias:alias,source:factor.source,factor_kind:factor.factor_kind,owner_username:rawOwner==='public'?'__public__':rawOwner});
}

/** Old metadata used runtime UniqueNameObject names; do not display their UUIDs. */
export function parameterLabel(definition:Row):string {
 const alias=String(definition.alias||''),name=String(definition.name||'');
 return !name||(name.startsWith(alias+':')&&/:[0-9a-f]{32}$/i.test(name))?alias:name;
}

function translatedLabel(labels:unknown,language:string,fallback:string):string {
 if(!labels||typeof labels!=='object')return fallback;
 const values=labels as Row,locale=language.replace('_','-').toLowerCase();
 for(const key of [locale,locale.split('-')[0],'en']){
  const value=values[key];if(typeof value==='string'&&value.trim())return value;
 }
 return fallback;
}

/** Localize a source-qualified option without dropping member or node identity. */
export function dataColumnOptionLabel(option:unknown,language:string):string {
 const row=option&&typeof option==='object'?option as Row:{};
 const ref=row.value&&typeof row.value==='object'?row.value as Row:row;
 const token=String(ref.factor_name_token||ref.column_key||'');
 const column=translatedLabel(row.column_labels??ref.column_labels,language,String(row.column_label||token));
 const bundle=translatedLabel(row.bundle_labels??ref.bundle_labels,language,String(row.bundle_label||ref.bundle_id||''));
 const member=translatedLabel(row.member_labels??ref.member_labels,language,String(row.member_label||ref.member_id||''));
 return [column,bundle,member,ref.node_id,ref.product_ref].filter(Boolean).join(' · ');
}
