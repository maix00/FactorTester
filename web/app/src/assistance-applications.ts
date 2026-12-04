import {assistedPageDocuments,type AssistedPageDocuments} from "./assisted-page-documents.ts";
type Request=(url:string,options?:RequestInit)=>Promise<any>;
/** Retry acknowledgments without applying the same draft twice. One controller per issued lease. */
export class AssistanceApplications {
  private after=0;
  private pending:Promise<void>|null=null;
  private stopped=false;
  private awaiting:{sequence:number;tabID:string;revision:number}|null=null;
  private result:{sequence:number;success:boolean;revision:number|null;error:string}|null=null;
  private controller=new AbortController();
  private request:Request;private profileID:string;private workspaceID:string;private pages:AssistedPageDocuments;
  constructor(request:Request,profileID:string,workspaceID:string,pages=assistedPageDocuments){
    this.request=request;this.profileID=profileID;this.workspaceID=workspaceID;this.pages=pages;
  }
  poll():Promise<void>{
    if(this.stopped)return Promise.resolve();if(this.pending)return this.pending;
    this.pending=this.drain().finally(()=>{this.pending=null;});return this.pending;
  }
  private async acknowledge():Promise<void>{
    const result=this.result;if(!result||this.stopped)return;
    await this.request('/api/client/profile-agent/assistance/acknowledge',{method:'POST',signal:this.controller.signal,
      body:JSON.stringify({profile_id:this.profileID,workspace_id:this.workspaceID,...result})});
    this.after=result.sequence;this.result=null;
  }
  private finishApplication():boolean {
    const waiting=this.awaiting;if(!waiting)return true;
    try {
      const state=this.pages.applicationState(waiting.tabID,waiting.revision);
      if(state==='queued')return false;
      if(state==='closed') {this.after=waiting.sequence;this.awaiting=null;return true;}
      this.result={sequence:waiting.sequence,success:true,revision:waiting.revision,error:''};
    } catch(error) {this.result={sequence:waiting.sequence,success:false,revision:null,error:error instanceof Error?error.message:String(error)};}
    this.awaiting=null;return true;
  }
  private async drain():Promise<void>{
    if(!this.finishApplication())return;
    await this.acknowledge();if(this.stopped)return;
    const query=new URLSearchParams({profile_id:this.profileID,workspace_id:this.workspaceID,after:String(this.after),wait:"20"});
    const response=await this.request(`/api/client/profile-agent/assistance/applications?${query}`,{signal:this.controller.signal});
    for(const item of response.applications||[]){
      if(this.stopped)return;
      if(!Number.isSafeInteger(item.sequence)||item.sequence<=this.after)continue;
      try{const revision=this.pages.apply(item);this.awaiting={sequence:item.sequence,tabID:item.tab_id,revision};if(!this.finishApplication())return;}
      catch(error){this.result={sequence:item.sequence,success:false,revision:null,error:error instanceof Error?error.message:String(error)};}
      await this.acknowledge();
    }
  }
  close():void{this.stopped=true;this.controller.abort();}
}
