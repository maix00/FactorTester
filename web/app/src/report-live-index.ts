/** Poll only a branch index; acknowledge a revision after successful reconciliation. */
export class ReportLiveIndex<T> {
  private stopped = false;
  private enabled = true;
  private pending:Promise<void> | null = null;
  private accepted:string | undefined;
  private epoch = 0;
  private recover = false;
  private read:(signal:AbortSignal)=>Promise<T>;
  private revision:(value:T)=>string;
  private reconcile:(value:T)=>void|Promise<void>;
  private failure:(error:unknown)=>void;
  private controller:AbortController;
  constructor(read:(signal:AbortSignal)=>Promise<T>, revision:(value:T)=>string,
              reconcile:(value:T)=>void|Promise<void>, failure:(error:unknown)=>void,
              controller = new AbortController()) {
    this.read=read;this.revision=revision;this.reconcile=reconcile;this.failure=failure;this.controller=controller;
  }

  setActive(active:boolean):void { this.enabled=active; if (!active) this.epoch++; }
  async refresh(force=false):Promise<void> {
    if (this.stopped || !this.enabled) return;
    if (this.pending) return this.pending;
    const epoch=this.epoch;
    this.pending=(async()=>{
      try {
        const value=await this.read(this.controller.signal);
        if (this.stopped || !this.enabled || epoch!==this.epoch) return;
        const revision=this.revision(value);
        if (force || this.recover || revision!==this.accepted) {
          await this.reconcile(value);
          if (!this.stopped && this.enabled && epoch===this.epoch) {this.accepted=revision;this.recover=false;}
        }
      } catch(error) {if (!this.stopped && this.enabled && epoch===this.epoch) {this.recover=true;this.failure(error);}}
    })().finally(()=>{this.pending=null;});
    return this.pending;
  }
  dispose():void {this.stopped=true;this.epoch++;this.controller.abort();}
}

/** Explicit version fields; old indexes without one compare bounded directory metadata only. */
export function reportIndexRevision(value:Record<string,any>):string {
  return JSON.stringify([value.generation ?? null,value.projection_hash ?? null,value.revision ?? null,value.chapters]);
}
