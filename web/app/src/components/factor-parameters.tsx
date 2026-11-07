import React,{useEffect,useRef,useState} from "react";
import {AutoComplete,Form,Input,Select,Space,Tooltip} from "antd";
import {InfoCircleOutlined} from "@ant-design/icons";
import {useTranslation} from "react-i18next";
import {dataColumnOptionLabel,parameterLabel} from "../factor-parameters.ts";
import {request} from "../configuration/api.ts";
import {FactorPicker} from "./library-picker.tsx";
type Row=Record<string,any>;
function stableColumnValue(value:unknown):unknown {
 if(Array.isArray(value))return value.map(stableColumnValue);
 if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(key=>[key,stableColumnValue((value as Row)[key])]));
 return value;
}
function columnOptionKey(value:unknown):string {
 return typeof value==='string'?`native:${value}`:`bundle:${JSON.stringify(stableColumnValue(value))}`;
}
function columnOptionsUrl(context:Row,query:string,offset:number):string {
 const params=new URLSearchParams();
 for(const key of ['product_ref','node_id','bundle_id','bundle_owner','member_id'])if(context[key])params.set(key,String(context[key]));
 if(context.manager_id)params.set('server_id',String(context.manager_id));
 if(query.trim())params.set('q',query.trim());
 params.set('offset',String(offset));params.set('limit','50');
 return `/api/test-authoring/data-column-options?${params.toString()}`;
}
function DataColumnInput({definition,value,onChange,disabled}:{definition:Row;value:unknown;onChange:(value:unknown)=>void;disabled:boolean}):React.ReactElement {
 const {i18n}=useTranslation();
 const context=definition.data_column_context&&typeof definition.data_column_context==='object'?definition.data_column_context as Row:{};
 const contextKey=JSON.stringify(context),hasRemoteContext=typeof context.product_ref==='string'&&!!context.product_ref;
 const [remoteOptions,setRemoteOptions]=useState<Row[]>([]),[search,setSearch]=useState('');
 const [loading,setLoading]=useState(false),[hasMore,setHasMore]=useState(false);
 const activePage=useRef<AbortController|null>(null);
 useEffect(()=>{
  activePage.current?.abort();
  if(!hasRemoteContext){setRemoteOptions([]);setHasMore(false);setLoading(false);return;}
  const controller=new AbortController();activePage.current=controller;setRemoteOptions([]);setHasMore(false);setLoading(true);
  const timer=setTimeout(()=>{void request(columnOptionsUrl(context,search,0),{signal:controller.signal}).then(result=>{
   if(!controller.signal.aborted){setRemoteOptions(result.options||[]);setHasMore(result.has_more===true);}
  }).catch(()=>{if(!controller.signal.aborted){setRemoteOptions([]);setHasMore(false);}}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});},180);
  return()=>{clearTimeout(timer);controller.abort();};
 },[contextKey,hasRemoteContext,search]);
 const loadMore=(event:React.UIEvent<HTMLDivElement>):void=>{
  const element=event.currentTarget;
  if(!hasRemoteContext||!hasMore||loading||element.scrollTop+element.clientHeight<element.scrollHeight-32)return;
  const controller=new AbortController();activePage.current?.abort();activePage.current=controller;setLoading(true);
  void request(columnOptionsUrl(context,search,remoteOptions.length),{signal:controller.signal}).then(result=>{
   if(!controller.signal.aborted){setRemoteOptions(current=>[...current,...(result.options||[])]);setHasMore(result.has_more===true);}
  }).catch(()=>{if(!controller.signal.aborted)setHasMore(false);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
 };
 const raw=[...(definition.options||[]),...(definition.data_column_options||[]),...remoteOptions];
 const options:Array<{value:string;label:string}>=[];
 const values=new Map<string,unknown>();
 for(const option of raw){
  const selected=option&&typeof option==='object'&&Object.prototype.hasOwnProperty.call(option,'value')?option.value:option;
  if(selected&&typeof selected==='object'){
   const ref=selected as Row;
   if(!ref.installation_ref||!ref.node_id||!ref.product_ref||!ref.bundle_fingerprint||!ref.member_id)continue;
  }
  const key=columnOptionKey(selected);
  if(values.has(key))continue;
  values.set(key,selected);
  const label=selected&&typeof selected==='object'
   ?dataColumnOptionLabel(option,i18n.language)
   :String(option?.label||selected||'');
  options.push({value:key,label:String(label||option?.label||selected)});
 }
 const selectedKey=value===undefined||value===null||value===''?undefined:columnOptionKey(value);
 if(selectedKey&&!values.has(selectedKey)){
  values.set(selectedKey,value);
  options.unshift({value:selectedKey,label:dataColumnOptionLabel(value,i18n.language)});
 }
 return <Select aria-label={parameterLabel(definition)} showSearch optionFilterProp="label" filterOption={hasRemoteContext?false:undefined} onSearch={hasRemoteContext?setSearch:undefined} onPopupScroll={hasRemoteContext?loadMore:undefined} loading={loading} allowClear disabled={disabled} value={selectedKey} options={options} onChange={key=>onChange(key?values.get(key):'')}/>;
}
function NestedFactorInput({definition,value,onChange,disabled,onPendingChange}:{definition:Row;value:unknown;onChange:(value:unknown)=>void;disabled:boolean;onPendingChange:(value:boolean)=>void}):React.ReactElement {
 const {t}=useTranslation();
 const ref=value&&typeof value==='object'?String((value as Row).ref||(value as Row).factor_ref||''):typeof value==='string'&&value.startsWith('factor:v2:')?value:'';
 const [mode,setMode]=useState(ref?'factor':'value');
 return <div className="tr-factor-parameter-input"><Select aria-label={`${parameterLabel(definition)} ${t("editor.inputKind")}`} value={mode} disabled={disabled} onChange={next=>{setMode(next);onChange('');}}
  options={[{value:'value',label:t('editor.literal')},{value:'factor',label:t('catalog.factors')}]}/>
 {mode==='factor'?<FactorPicker label={parameterLabel(definition)} value={ref} disabled={disabled} onSelect={onChange} onPendingChange={onPendingChange}/>:
 <AutoComplete aria-label={parameterLabel(definition)} value={typeof value==='object'?'':String(value??'')} disabled={disabled} options={definition.options||[]} onChange={onChange}/>}</div>;
}
export function FactorParameters({definitions,values,onChange,disabled=false,onPendingChange}:{definitions:Row[];values:Row;onChange:(values:Row)=>void;disabled?:boolean;onPendingChange?:(value:boolean)=>void}):React.ReactElement {
 useEffect(()=>()=>onPendingChange?.(false),[onPendingChange]);
 const {t}=useTranslation();
 const [pending,setPending]=useState<Set<string>>(()=>new Set());
 useEffect(()=>{onPendingChange?.(pending.size>0);},[pending,onPendingChange]);
 return <>{definitions.filter(row=>row.alias).map(definition=>{
  const alias=String(definition.alias),label=parameterLabel(definition),value=values[alias];
  const update=(next:unknown):void=>onChange({...values,[alias]:next});
  const options:Array<{value:string;label:string}>=(definition.options||[]).map((option:{value:string;label:string})=>alias==="$Rev"?{...option,label:t(String(option.value)==="1"?"editor.reversalOn":"editor.reversalOff")}:option);
  const selected=typeof value==='boolean'?(value?'1':'0'):value==null?undefined:String(value);
  return <Form.Item key={alias} label={<Space size={6}>{label}{definition.desc?<Tooltip title={definition.desc}><InfoCircleOutlined/></Tooltip>:null}</Space>}>
   {definition.type==='FactorParam'?<NestedFactorInput key={alias} definition={definition} value={value} onChange={update} disabled={disabled} onPendingChange={busy=>setPending(current=>{if(current.has(alias)===busy)return current;const next=new Set(current);if(busy)next.add(alias);else next.delete(alias);return next;})}/>:
    definition.type==='DataColumnParam'?<DataColumnInput definition={definition} value={value} disabled={disabled} onChange={update}/>:
    definition.input_mode==='enum'?<Select aria-label={label} disabled={disabled} value={selected} options={options} onChange={update}/>:
    definition.input_mode==='enum_custom'?<AutoComplete aria-label={label} disabled={disabled} value={selected} options={options} onChange={update}/>:
    <Input aria-label={label} disabled={disabled} value={selected??''} onChange={event=>update(event.target.value)}/>}
  </Form.Item>;
 })}</>;
}
