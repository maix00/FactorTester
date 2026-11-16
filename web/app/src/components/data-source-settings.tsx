import React,{useEffect,useRef,useState} from "react";
import {Alert,Button,Checkbox,Drawer,Empty,Form,Input,Modal,Radio,Select,Space,Spin,Tag,Tooltip} from "antd";
import {PlusOutlined,ReloadOutlined} from "@ant-design/icons";
import {useTranslation} from "react-i18next";
import {hasDataSourceBridge,sourceCredentialPayload,type BrokerMode,type ClientBundleInstallation,type SourceConnection,type SourcePreset} from "../data-source-bridge.ts";
import {buildTigerCredentials,tigerCredentialModes} from "../data-source-credentials.ts";
import {useDataSources} from "./use-data-sources.ts";
import {SettingsFields} from "./settings-fields.tsx";
import {TRDataTable} from "./data-table.tsx";

export function DataSourceSettings():React.ReactElement {
 const {t}=useTranslation(),sources=useDataSources();const [editor,setEditor]=useState<SourceConnection|null|false>(false),[saving,setSaving]=useState(false),[busy,setBusy]=useState("");
 const [entry,setEntry]=useState("existing"),[form]=Form.useForm(),modes=Form.useWatch("modes",form)||[];
 const provider=Form.useWatch("provider",form) as string|undefined;
 const presets:SourcePreset[]=sources.snapshot?.presets ?? [{id:"tiger",name:"Tiger Brokers"}];
 const preset=presets.find(item=>item.id===provider);
 const allowedModes=preset?.account_modes ?? ["paper","live"];
 const canImport=provider==="tiger"&&Boolean(sources.snapshot?.import_modes.length);
 const [products,setProducts]=useState<SourceConnection|null>(null);
 const existingModes=new Set<BrokerMode>(editor?editor.accounts.map(account=>account.mode):[]);
 const credentialRule={validator:async(_:unknown,value:unknown)=>{
  const values=form.getFieldsValue();
  if(tigerCredentialModes((values.modes||[]) as BrokerMode[],values,existingModes).length>0&&!(typeof value==="string"&&value.trim()))throw new Error(t("dataSources.credentialsRequired"));
 }};
 const accountRule=(mode:BrokerMode)=>({validator:async(_:unknown,value:unknown)=>{
  const values=form.getFieldsValue();
  const required=tigerCredentialModes([mode],{...values,[mode]:value},existingModes).length>0;
  if(required&&!(typeof value==="string"&&value.trim()))throw new Error(t("dataSources.credentialsRequired"));
 }});
 if(!hasDataSourceBridge(window))return <></>;
 const open=(value:SourceConnection|null)=>{
  const chosen=presets.find(item=>item.id===value?.provider)??presets[0];
  if(!chosen)return;
  setEntry(!value&&chosen.id==="tiger"&&sources.snapshot?.import_modes.length?"existing":"manual");
  form.resetFields();form.setFieldsValue({provider:value?.provider??chosen.id,name:value?.name??chosen.name,
    modes:value?.accounts.map(a=>a.mode)??[chosen.account_modes?.[0]??"paper"]});setEditor(value);
 };
 const failure=(code:string)=>t(`dataSources.errors.${code}`,{defaultValue:t("dataSources.requestFailed")});
 const bundleFor=(accountID:string)=> (sources.snapshot?.bundle_installations||[]).find(item=>item.account_id===accountID);
 const save=async(values:Record<string,any>)=>{setSaving(true);try{
  const chosen=presets.find(item=>item.id===values.provider);
  if(!chosen)return;
  const credentials=chosen.id==="tiger"
    ?buildTigerCredentials(values.modes as BrokerMode[],values,existingModes)
    :sourceCredentialPayload(chosen,values.modes,values.adapter_credentials??{});
  await sources.perform(entry==="existing"?"import_existing":"save",{name:values.name,provider:values.provider,modes:values.modes,...(editor?{id:editor.id}:{}),...(entry==="manual"?{credentials}:{})});
  form.resetFields();setEditor(false);
 }catch{}finally{setSaving(false);}};
 const check=async(account:string)=>{setBusy(account);try{await sources.perform("probe",{account_id:account});}catch{}finally{setBusy("");}};
 return <section aria-label={t("dataSources.title")}>
  <div className="tr-data-sources-toolbar"><Button icon={<PlusOutlined/>} onClick={()=>open(null)}>{t("dataSources.add")}</Button><Button type="text" icon={<ReloadOutlined/>} aria-label={t("configuration.reload")} onClick={sources.reload}/></div>
  {sources.error?<Alert type="error" message={failure(sources.error)}/>:null}
  {sources.snapshot&&!sources.snapshot.runtime_available?<Alert type="info" message={t("dataSources.sdkMissing")}/>:null}
  <Spin spinning={sources.loading}>{sources.snapshot?.connections.length?<div className="tr-data-source-list">{sources.snapshot.connections.map(source=><section className="tr-settings-card" key={source.id}>
   <div className="tr-data-source-heading"><strong>{source.name}</strong><Space size={4}><Button type="text" onClick={()=>setProducts(source)}>{t("dataSources.products")}</Button><Button type="text" onClick={()=>open(source)}>{t("dataSources.edit")}</Button><Button type="text" onClick={()=>Modal.confirm({title:t("dataSources.removeTitle"),onOk:()=>sources.perform("remove",{id:source.id})})}>{t("dataSources.remove")}</Button></Space></div>
   <SettingsFields items={source.accounts.map(account=>({key:account.id,label:t(`dataSources.${account.mode}`),value:account,render:()=> <Space wrap size={8}>
    {bundleFor(account.id)?<Tooltip title={`${bundleFor(account.id)?.owner} · ${bundleFor(account.id)?.installation_id} · ${bundleFor(account.id)?.bundle_fingerprint}`}><Tag>{bundleFor(account.id)?.bundle_id} · {account.mode}</Tag></Tooltip>:null}
    {account.accountMask?<span>{account.accountMask}</span>:null}<Tag color={account.mode==="live"?"orange":"blue"}>{t(`dataSources.${account.mode}`)}</Tag>
    <Tooltip title={account.quotePermissions.length?account.quotePermissions.join(" · "):t("dataSources.none")}><span>{t(`dataSources.${account.connection}`,{defaultValue:t("dataSources.not_checked")})}</span></Tooltip>
    <Button size="small" loading={busy===account.id} disabled={!!busy&&busy!==account.id} onClick={()=>void check(account.id)}>{t("dataSources.check")}</Button>
   </Space>}))}/>
  </section>)}</div>:!sources.loading?<Empty description={t("dataSources.empty")}/>:null}</Spin>
  <Drawer open={editor!==false} onClose={()=>{if(!saving){setEditor(false);form.resetFields();}}} destroyOnHidden width="min(520px,100vw)" title={t(editor?"dataSources.edit":"dataSources.add")} extra={<Button type="primary" loading={saving} onClick={()=>form.submit()}>{t("dataSources.save")}</Button>}>
   {sources.error?<Alert type="error" message={failure(sources.error)}/>:null}
   <Form form={form} layout="vertical" onFinish={save} autoComplete="off" preserve={false}>
    <Form.Item name="provider" label={t("dataSources.type")} rules={[{required:true}]}><Select
      disabled={Boolean(editor)} options={presets.map(item=>({value:item.id,label:item.name}))}
      onChange={id=>{
        const chosen=presets.find(item=>item.id===id);
        setEntry("manual");
        form.resetFields(["adapter_credentials","tiger_id","private_key","paper","live"]);
        form.setFieldsValue({name:chosen?.name??"",modes:[chosen?.account_modes?.[0]??"paper"]});
      }}/></Form.Item>
    <Form.Item name="name" label={t("dataSources.name")} rules={[{required:true,max:64}]}><Input/></Form.Item>
    {canImport?<Radio.Group value={entry} onChange={event=>setEntry(event.target.value)} options={[{value:"existing",label:t("dataSources.existing")},{value:"manual",label:t("dataSources.manual")}]} />:null}
    <Form.Item name="modes" label={t("dataSources.accounts")} rules={[{required:true}]}><Checkbox.Group options={allowedModes.map(value=>({value,label:t(`dataSources.${value}`),disabled:entry==="existing"&&!sources.snapshot?.import_modes.includes(value)}))}/></Form.Item>
    {provider==="tiger"&&entry==="manual"?<>
     <Form.Item name="tiger_id" label={t("dataSources.developer")} rules={[credentialRule]}><Input.Password autoComplete="new-password" placeholder={editor?t("dataSources.keep"):undefined}/></Form.Item>
     <Form.Item name="private_key" label={t("dataSources.key")} rules={[credentialRule]}><Input.TextArea rows={4} spellCheck={false} autoComplete="off" placeholder={editor?t("dataSources.keep"):undefined}/></Form.Item>
     {modes.map((mode:BrokerMode)=><Form.Item key={mode} name={mode} label={t(`dataSources.${mode}Account`)} rules={[accountRule(mode)]}><Input.Password autoComplete="new-password" placeholder={editor?t("dataSources.keep"):undefined}/></Form.Item>)}
    </>:null}
    {provider!=="tiger"?modes.flatMap((mode:BrokerMode)=>(preset?.credential_fields??[]).map(field=>
      <Form.Item key={`${mode}:${field.id}`} name={["adapter_credentials",mode,field.id]}
        label={`${t(`dataSources.${mode}`)} · ${field.label}`}>
        {field.secret===false?<Input autoComplete="off"/>:<Input.Password autoComplete="new-password"/>}
      </Form.Item>
    )):null}
   </Form>
  </Drawer>
  {products?<DataSourceProducts source={products} installations={sources.snapshot?.bundle_installations||[]} perform={sources.perform} onClose={()=>setProducts(null)}/>:null}
 </section>;
}

function DataSourceProducts({source,installations,perform,onClose}:{source:SourceConnection;installations:ClientBundleInstallation[];perform:(action:string,payload?:Record<string,unknown>)=>Promise<Record<string,any>>;onClose:()=>void}):React.ReactElement {
 const {t}=useTranslation();const [account,setAccount]=useState(source.accounts[0]?.id),[kind,setKind]=useState("stock"),[market,setMarket]=useState("HK"),[query,setQuery]=useState(""),[page,setPage]=useState(1),[loadedPage,setLoadedPage]=useState<{key:string;value:Record<string,any>}|null>(null),[error,setError]=useState(""),[loading,setLoading]=useState(false),[revision,setRevision]=useState(0),[exchanges,setExchanges]=useState<string[]>([]);
 const generation=useRef(0),scopeGeneration=useRef(0);const [pageSize,setPageSize]=useState(50);
 const bundle=installations.find(item=>item.account_id===account);
 const [quotes,setQuotes]=useState<Record<string,string>>({}),[quoteBusy,setQuoteBusy]=useState("");
 const pageKey=JSON.stringify([account,kind,market,query,page,pageSize,revision]);
 const result=loadedPage?.key===pageKey?loadedPage.value:null;
 useEffect(()=>{
  const current=++generation.current;
  setQuotes({});
  setLoading(Boolean(market));
  setError("");
  const timer=market?window.setTimeout(()=>{
   void perform("catalog_page",{account_id:account,kind,market,query,page,limit:pageSize})
    .then(value=>{if(current===generation.current)setLoadedPage({key:pageKey,value});})
    .catch(reason=>{if(current===generation.current)setError(reason.message);})
    .finally(()=>{if(current===generation.current)setLoading(false);});
  },200):undefined;
  return()=>{generation.current++;window.clearTimeout(timer);};
 },[account,kind,market,query,page,pageSize,pageKey,perform]);
 const refresh=async()=>{
  const current=++generation.current;
  setLoading(true);setError("");
  try{
   await perform("catalog_refresh",{account_id:account,kind,market});
   if(current===generation.current){setPage(1);setRevision(value=>value+1);}
  }catch(reason){
   if(current===generation.current){setError(reason instanceof Error?reason.message:"");setLoading(false);}
  }
 };
 const chooseKind=async(value:string)=>{const current=++scopeGeneration.current;setKind(value);setPage(1);if(value==="stock"){setMarket("HK");return;}
  setMarket("");try{const value=await perform("catalog_scopes",{account_id:account,kind:"future",market:"HK"});if(scopeGeneration.current!==current)return;const codes=value.exchanges as string[];setExchanges(codes);setMarket(codes[0]||"");}catch(reason){if(scopeGeneration.current===current)setError(reason instanceof Error?reason.message:"");}};
 const checkQuote=async(ref:string)=>{const current=generation.current;setQuoteBusy(ref);try{const value=await perform("quote_probe",{account_id:account,kind,market,product_ref:ref});if(current===generation.current)setQuotes(previous=>({...previous,[ref]:value.quote_status}));}catch(reason){if(current===generation.current)setError(reason instanceof Error?reason.message:"");}finally{setQuoteBusy("");}};
 return <Drawer open title={<Space>{source.name} · {t("dataSources.products")}{bundle?<Tooltip title={`${bundle.owner} · ${bundle.installation_id} · ${bundle.bundle_fingerprint}`}><Tag>{bundle.bundle_id} · {bundle.account_mode}</Tag></Tooltip>:null}</Space>} onClose={onClose} width="min(820px,100vw)">
  <div className="tr-data-sources-toolbar"><Select aria-label={t("dataSources.accounts")} value={account} onChange={value=>{scopeGeneration.current++;setAccount(value);setKind("stock");setMarket("HK");setExchanges([]);setPage(1);}} options={source.accounts.map(a=>({value:a.id,label:t(`dataSources.${a.mode}`)}))}/>
   <Select value={kind} onChange={value=>void chooseKind(value)} options={[{value:"stock",label:t("dataSources.stock")},{value:"future",label:t("dataSources.future")}]}/>
   <Select aria-label={t("dataSources.market")} value={market||undefined} onChange={value=>{setMarket(value);setPage(1);}} options={(kind==="stock"?["HK","US","CN"]:exchanges).map(value=>({value,label:value}))}/>
   <Button icon={<ReloadOutlined/>} disabled={!market} loading={loading} onClick={()=>void refresh()}>{t("dataSources.refresh")}</Button></div>
  <Input.Search aria-label={t("dataSources.query")} placeholder={t("dataSources.query")} value={query} onChange={event=>{setQuery(event.target.value);setPage(1);}}/>
  {error?<Alert type="error" message={t(`dataSources.errors.${error}`,{defaultValue:t("dataSources.requestFailed")})}/>:null}
  <TRDataTable rows={result?.products||[]} rowKey="product_ref" loading={loading} pagination={{page,pageSize,pageSizeOptions:[20,50],total:result?.total||0,onChange:(value,size)=>{setPage(value);setPageSize(size);}}} columns={[{title:t("dataSources.symbol"),dataIndex:"source_product_ref"},{title:t("dataSources.name"),dataIndex:"name"},{title:t("dataSources.connection"),render:(_:unknown,row:any)=> <Space><Tooltip title={t("dataSources.catalogOnly")}>{quotes[row.product_ref]?t(`dataSources.${quotes[row.product_ref]}`):t("dataSources.unknownAvailability")}</Tooltip><Button type="text" loading={quoteBusy===row.product_ref} disabled={!!quoteBusy&&quoteBusy!==row.product_ref} onClick={()=>void checkQuote(row.product_ref)}>{t("dataSources.checkQuote")}</Button></Space>}]}/>
 </Drawer>;
}
