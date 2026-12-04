/** Per-tab documents, not DOM state. Applications never save or start a Run. */
export type AssistedPage = {tab_id:string;kind:string;research_id?:string;assistance:{schema_version:1;page_kind:string;view:Record<string,unknown>;
  navigation:Record<string,unknown>;document_schema:Record<string,unknown>;document:Record<string,unknown>;revision:number}};
export type PageAdapter = {read:()=>Record<string,unknown>;validate:(value:Record<string,unknown>)=>void;write:(value:Record<string,unknown>)=>void};
export type PageApplication = {sequence:number;tab_id:string;expected_revision:number;document:Record<string,unknown>};
type Entry = {page:AssistedPage;adapter:PageAdapter|null;validate:PageAdapter["validate"];active:boolean;staged:boolean;appliedRevision:number|null;failedRevision:number|null;applicationError:string};
export class AssistedPageDocuments {
  private entries=new Map<string,Entry>();
  private retiredRevision=0;
  private listeners=new Set<()=>void>();
  subscribe=(listener:()=>void):(()=>void)=>{this.listeners.add(listener);return()=>this.listeners.delete(listener);};
  private changed():void {this.listeners.forEach(listener=>listener());}
  register(page:AssistedPage,adapter:PageAdapter,active:boolean):void {
    const old=this.entries.get(page.tab_id);
    if(old){old.adapter=adapter;old.validate=adapter.validate;this.activate(page.tab_id,active);return;}
    const registered=structuredClone(page);registered.assistance.revision=Math.max(registered.assistance.revision,this.retiredRevision);
    this.entries.set(page.tab_id,{page:registered,adapter,validate:adapter.validate,active,staged:false,appliedRevision:null,failedRevision:null,applicationError:""});this.changed();
  }
  update(id:string,document:Record<string,unknown>,schema:Record<string,unknown>,view:Record<string,unknown>):void {
    const entry=this.entries.get(id);if(!entry)return;
    if(entry.staged){
      if(entry.page.assistance.document_schema===schema && JSON.stringify(entry.page.assistance.view)===JSON.stringify(view))return;
      entry.page={...entry.page,assistance:{...entry.page.assistance,document_schema:schema,view}};
      this.changed();return;
    }
    const previous=entry.page.assistance;
    const sameDocument=JSON.stringify(previous.document)===JSON.stringify(document);
    if(sameDocument && previous.document_schema===schema && JSON.stringify(previous.view)===JSON.stringify(view))return;
    entry.page={...entry.page,assistance:{...previous,document:structuredClone(document),document_schema:schema,view,
      revision:previous.revision+(sameDocument?0:1)}};this.changed();
  }
  activate(id:string,active:boolean):void {
    const entry=this.entries.get(id);if(!entry)return;
    const changed=entry.active!==active;entry.active=active;
    if(active && entry.staged && entry.adapter){
      try {
        const document=structuredClone(entry.page.assistance.document);
        entry.adapter.validate(document);entry.adapter.write(document);
        entry.appliedRevision=entry.page.assistance.revision;
      } catch(error) {
        entry.failedRevision=entry.page.assistance.revision;
        entry.applicationError=error instanceof Error?error.message:String(error);
        entry.page={...entry.page,assistance:{...entry.page.assistance,document:entry.adapter.read(),revision:entry.page.assistance.revision+1}};
      }
      entry.staged=false;
    }
    if(changed)this.changed();
  }
  /** Park only for a cache eviction; close a tab explicitly to reject further applies. */
  park(id:string):void {const entry=this.entries.get(id);if(entry){entry.adapter=null;entry.active=false;this.changed();}}
  close(id:string):void {const entry=this.entries.get(id);if(entry){this.retiredRevision=Math.max(this.retiredRevision,entry.page.assistance.revision+1);this.entries.delete(id);this.changed();}}
  hasPages():boolean {return this.entries.size>0;}
  snapshot():{tabs:AssistedPage[];active_tab_id:string} {
    return {tabs:[...this.entries.values()].map(entry=>structuredClone(entry.page)),
      active_tab_id:[...this.entries.values()].find(entry=>entry.active)?.page.tab_id||""};
  }
  applicationState(id:string,revision:number):"queued"|"applied"|"closed" {
    const entry=this.entries.get(id);if(!entry)return "closed";
    if(entry.failedRevision===revision)throw Error(entry.applicationError);
    if(entry.appliedRevision===revision)return "applied";
    if(entry.staged && entry.page.assistance.revision===revision)return "queued";
    throw Error("Page revision conflict");
  }
  apply(value:PageApplication):number {
    const entry=this.entries.get(value.tab_id);if(!entry)throw Error("Assisted page is closed");
    if(value.expected_revision!==entry.page.assistance.revision)throw Error("Page revision conflict");
    entry.validate(value.document);
    const document=structuredClone(value.document);
    if(entry.active && entry.adapter)entry.adapter.write(document);
    entry.staged=!entry.active;
    entry.page={...entry.page,assistance:{...entry.page.assistance,document,revision:entry.page.assistance.revision+1}};
    if(entry.active && entry.adapter)entry.appliedRevision=entry.page.assistance.revision;
    this.changed();return entry.page.assistance.revision;
  }
}
export const assistedPageDocuments=new AssistedPageDocuments();
