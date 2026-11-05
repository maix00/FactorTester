import React,{useState} from "react";
import {Alert,Button,Card,Empty,Modal,Space,Tag,Tooltip} from "antd";
import {useTranslation} from "react-i18next";
import {hasDataSourceBridge,type ClientBundleInstallation,type SourceAccount} from "../data-source-bridge.ts";
import {useDataSources} from "./use-data-sources.ts";
import {TRDataTable} from "./data-table.tsx";

export function ClientBrokerAccounts():React.ReactElement {
 const {t}=useTranslation();const sources=useDataSources(),[open,setOpen]=useState(false),[selected,setSelected]=useState<React.Key[]>([]),[busy,setBusy]=useState(false);
 const available=hasDataSourceBridge(window);
 if(!available)return <></>;
 const rows=(sources.snapshot?.connections||[]).flatMap(source=>source.accounts.map(account=>({...account,sourceName:source.name,bundle:(sources.snapshot?.bundle_installations||[]).find(item=>item.account_id===account.id)})));
 const attach=async()=>{setBusy(true);try{await sources.perform("attach",{account_ids:selected});setOpen(false);setSelected([]);}catch{}finally{setBusy(false);}};
 const columns=[{title:t("dataSources.source"),dataIndex:"sourceName"},{title:t("dataSources.bundle"),dataIndex:"bundle",render:(value:ClientBundleInstallation|undefined)=>value?<Tooltip title={`${value.owner} · ${value.installation_id} · ${value.bundle_fingerprint}`}><Tag>{value.bundle_id} · {value.account_mode}</Tag></Tooltip>:"—"},{title:t("dataSources.accounts"),dataIndex:"mode",render:(mode:string)=><Tag color={mode==="live"?"orange":"blue"}>{t(`dataSources.${mode}`)}</Tag>},{title:t("dataSources.connection"),dataIndex:"connection",render:(value:string)=>t(`dataSources.${value}`,{defaultValue:t("dataSources.not_checked")})}];
 return <Card title={t("trading.accounts")} extra={available?<Button onClick={()=>setOpen(true)}>{t("dataSources.addAccount")}</Button>:null}>
  {sources.error?<Alert type="error" message={t(`dataSources.errors.${sources.error}`,{defaultValue:t("dataSources.requestFailed")})}/>:null}
  {rows.some(a=>a.attached)?<TRDataTable rows={rows.filter(a=>a.attached)} rowKey="id" loading={sources.loading} pagination={{page:1,pageSize:64,total:rows.filter(a=>a.attached).length,hideOnSinglePage:true,onChange:()=>undefined}} columns={[...columns,{title:"",key:"actions",render:(_:unknown,row:SourceAccount)=><Button type="text" onClick={()=>void sources.perform("detach",{account_ids:[row.id]}).catch(()=>undefined)}>{t("dataSources.detach")}</Button>}]}/>:<Empty description={t("trading.accountUnreported")}/>}
  <Modal open={open} title={t("dataSources.selectAccount")} onCancel={()=>setOpen(false)} onOk={()=>void attach()} okButtonProps={{disabled:!selected.length,loading:busy}} destroyOnHidden>
   {sources.error?<Alert type="error" message={t(`dataSources.errors.${sources.error}`,{defaultValue:t("dataSources.requestFailed")})}/>:null}
   <TRDataTable rows={rows.filter(a=>!a.attached)} rowKey="id" columns={columns} loading={sources.loading} pagination={{page:1,pageSize:64,total:rows.filter(a=>!a.attached).length,hideOnSinglePage:true,onChange:()=>undefined}} rowSelection={{selectedRowKeys:selected,onChange:setSelected}}/>
  </Modal>
 </Card>;
}
