import React, { useEffect, useState } from "react";
import { Alert, Button, Empty, Form, Input, Select, Space, Tag, Typography } from "antd";
import { useTranslation } from "react-i18next";
import { useCompactLayout } from "../configuration/layout.ts";
import { request } from "../configuration/api.ts";
import { usePageInstance } from "../page-instance.ts";
import { DetailsPanel } from "./details-panel.tsx";
import { TRDataTable } from "./data-table.tsx";

const base = "/api/test-authoring/source-tasks";
type Task = {task_ref:string;label:string;timezone:string;task_key:string;installation:{bundle_id:string;node_id:string;installation_id:string};service_port:number};
type Schedule = {schedule_id:string;at_time:string;enabled:number;last_job_id:string;last_error:string;selector:{task_key:string;timezone:string;installation:Task["installation"]}};
function businessDate(zone:string):string {
 const parts = new Intl.DateTimeFormat("en",{timeZone:zone,year:"numeric",month:"2-digit",day:"2-digit"}).formatToParts(new Date());
 const part=(type:string)=>parts.find(item=>item.type===type)?.value;
 return `${part("year")}-${part("month")}-${part("day")}`;
}
export function SourceTasksPanel({onClose}:{onClose:()=>void}):React.ReactElement {
 const {t}=useTranslation(),instance=usePageInstance(),mobile=useCompactLayout();
 const [tasks,setTasks]=useState<Task[]>([]),[schedules,setSchedules]=useState<Schedule[]>([]);
 const [selected,setSelected]=useState(""),[date,setDate]=useState(""),[at,setAt]=useState("09:00");
 const [loading,setLoading]=useState(true),[busy,setBusy]=useState(false),[error,setError]=useState(""),[saved,setSaved]=useState(false),[revision,setRevision]=useState(0);
 const [page,setPage]=useState(1),[size,setSize]=useState(10);
 useEffect(()=>{
  const controller=new AbortController();setLoading(true);
  Promise.all([request(base,{signal:controller.signal}),request(base+"/schedules",{signal:controller.signal})]).then(([offers,plans])=>{
   if(controller.signal.aborted)return;
   setTasks(offers.tasks);setSchedules(plans.schedules);
   setSelected(current=>offers.tasks.some((task:Task)=>task.task_ref===current)?current:offers.tasks[0]?.task_ref||"");
  }).catch(reason=>{if(!controller.signal.aborted)setError(reason.message);}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});
  return ()=>controller.abort();
 },[revision]);
 const task=tasks.find(item=>item.task_ref===selected);
 useEffect(()=>{if(task)setDate(businessDate(task.timezone));},[task?.task_ref]);
 async function post(suffix:string,payload:unknown):Promise<any> {
  return request(base+suffix,{method:"POST",body:JSON.stringify(payload)});
 }
 async function act(action:()=>Promise<void>):Promise<void> {
  setBusy(true);setError("");setSaved(false);
  try{await action();}catch(reason){setError((reason as Error).message);}finally{setBusy(false);}
 }
 function open(jobId:string,port?:number):void{instance.open("job-detail",{jobId,servicePort:port});onClose();}
 return <DetailsPanel title={t("sourceTasks.title")} onClose={onClose} width={820}>
  <Space direction="vertical" size="middle" style={{width:"100%"}}>
   {error?<Alert type="error" message={error}/>:null}
   {saved?<Alert type="success" message={t("sourceTasks.saved")}/>:null}
   {!loading&&!tasks.length?<Empty description={t("sourceTasks.empty")}/>:<Form layout="vertical" style={{marginBottom:0}}>
    <Form.Item label={t("sourceTasks.task")}><Select aria-label={t("sourceTasks.task")} loading={loading} value={selected||undefined} onChange={setSelected} options={tasks.map(item=>({value:item.task_ref,label:`${item.label} · ${item.installation.bundle_id} · ${item.installation.node_id}`}))}/></Form.Item>
    {task?<Typography.Text type="secondary">{task.installation.bundle_id} · {task.installation.node_id} · {t("sourceTasks.timezone",{zone:task.timezone})}</Typography.Text>:null}
    <div className="tr-page-filters" style={{marginTop:16,alignItems:"end"}}>
     <Form.Item label={t("sourceTasks.date")} style={{marginBottom:0}}><Input type="date" aria-label={t("sourceTasks.date")} value={date} onChange={event=>setDate(event.target.value)}/></Form.Item>
     <Button type="primary" disabled={!task||!date} loading={busy} onClick={()=>void act(async()=>{const result=await post("/runs",{task_ref:selected,as_of:date});open(result.job_id,result.service_port);})}>{t("sourceTasks.run")}</Button>
    </div>
    <div className="tr-page-filters" style={{marginTop:16,alignItems:"end"}}>
     <Form.Item label={t("sourceTasks.daily")} style={{marginBottom:0}}><Input type="time" aria-label={t("sourceTasks.daily")} value={at} onChange={event=>setAt(event.target.value)}/></Form.Item>
     <Button disabled={!task||!at} loading={busy} onClick={()=>void act(async()=>{await post("/schedules",{task_ref:selected,at_time:at,enabled:true});setSaved(true);setRevision(value=>value+1);})}>{t("sourceTasks.save")}</Button>
    </div>
   </Form>}
   {schedules.length?<><Typography.Title level={5} style={{margin:"8px 0"}}>{t("sourceTasks.schedules")}</Typography.Title>
    <TRDataTable rows={schedules} rowKey="schedule_id" loading={loading} pagination={{page,pageSize:size,total:schedules.length,hideOnSinglePage:true,onChange:(p,s)=>{setPage(p);setSize(s);}}} columns={[
     {title:t("sourceTasks.task"),key:"task",render:(_,row)=><>{tasks.find(item=>item.task_key===row.selector.task_key&&item.installation.installation_id===row.selector.installation.installation_id&&item.installation.node_id===row.selector.installation.node_id&&item.installation.bundle_id===row.selector.installation.bundle_id)?.label||row.selector.task_key}{mobile?<Typography.Text type="secondary" style={{display:"block",fontSize:12}}>{row.selector.installation.bundle_id} · {row.selector.installation.node_id}</Typography.Text>:null}</>},
     {title:t("sourceTasks.source"),key:"source",responsive:["md"],render:(_,row)=>`${row.selector.installation.bundle_id} · ${row.selector.installation.node_id}`},
     {title:t("sourceTasks.daily"),key:"time",render:(_,row)=>`${row.at_time} · ${row.selector.timezone}`},
     {title:t("jobs.status"),key:"state",render:(_,row)=><Tag>{t(`sourceTasks.${row.enabled?(row.last_error?"waiting":"enabled"):"paused"}`)}</Tag>},
     {title:t("jobs.action"),key:"actions",render:(_,row)=><Space>{row.enabled?<Button size="small" disabled={busy} onClick={()=>void act(async()=>{await post("/schedules",{schedule_id:row.schedule_id,enabled:false});setRevision(value=>value+1);})}>{t("sourceTasks.stop")}</Button>:null}{row.last_job_id?<Button type="link" size="small" onClick={()=>open(row.last_job_id)}>{t("sourceTasks.openJob")}</Button>:null}</Space>},
    ]}/></>:null}
  </Space>
 </DetailsPanel>;
}
