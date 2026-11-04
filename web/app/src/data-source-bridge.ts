export type BrokerMode = "paper" | "live";
export type SourceAccount = {id:string;mode:BrokerMode;attached:boolean;connection:string;accountMask:string;quotePermissions:string[];errorCode?:string};
export type SourceConnection = {id:string;name:string;provider:string;accounts:SourceAccount[]};
export type ClientBundleInstallation = {bundle_id:string;bundle_version:string;bundle_fingerprint:string;installation_id:string;owner:string;device_id:string;source_id:string;account_id:string;account_mode:BrokerMode;execution_location:"client";registered_node:false;members:{id:string;kind:string;data_type:string;frequency:string|null;sampling_mode:string;delivery_mode:string;market_depth:string}[]};
export type SourceSnapshot = {connections:SourceConnection[];bundle_installations?:ClientBundleInstallation[];runtime_available:boolean;import_modes:BrokerMode[];deviceID:string};
export type SourceTransport = {request:(message:Record<string,unknown>)=>Promise<Record<string,any>>};

/** Common client contract; native shells supply transport and credential storage. */
export function dataSourceTransport(host:unknown):SourceTransport|null {
  if(!host || typeof host!=="object")return null;
  const value=host as {tradeResearchClient?:{dataSources?:SourceTransport};webkit?:{messageHandlers?:Record<string,{postMessage?:(value:unknown)=>Promise<Record<string,any>>}>}};
  const shared=value.tradeResearchClient?.dataSources;
  if(shared && typeof shared.request==="function")return shared;
  const handler=value.webkit?.messageHandlers?.tradeResearchDataSources;
  return handler && typeof handler.postMessage==="function" ? {request:message=>handler.postMessage!(message)} : null;
}
export function hasDataSourceBridge(host:unknown):boolean{return dataSourceTransport(host)!==null;}

export class DataSourceBridge {
  private readonly transport: SourceTransport;

  constructor(transport: SourceTransport) {
    this.transport = transport;
  }
  async request(action:string,payload:Record<string,unknown>={}):Promise<Record<string,any>> {
    const message={...payload,action};
    if(new TextEncoder().encode(JSON.stringify(message)).length>65536)throw new Error("source_invalid_configuration");
    let timer:ReturnType<typeof setTimeout>|undefined;
    try {
      const result=await Promise.race([this.transport.request(message),new Promise<never>((_,reject)=>{timer=setTimeout(()=>reject(new Error("source_request_timeout")),30000);})]);
      if(!result || typeof result!=="object" || result.success===false || result.status==="error")throw new Error(result?.code||"source_request_failed");
      return result;
    } finally {if(timer)clearTimeout(timer);}
  }
}
