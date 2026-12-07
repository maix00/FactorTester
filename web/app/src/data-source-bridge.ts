export type BrokerMode = "paper" | "live";
export type SourceAccount = {id:string;mode:BrokerMode;attached:boolean;connection:string;accountMask:string;quotePermissions:string[];errorCode?:string};
export type SourceConnection = {id:string;name:string;provider:string;accounts:SourceAccount[]};
export type ClientBundleInstallation = {bundle_id:string;bundle_version:string;bundle_fingerprint:string;installation_id:string;owner:string;device_id:string;source_id:string;account_id:string;account_mode:BrokerMode;execution_location:"client";registered_node:false;members:{id:string;kind:string;data_type:string;frequency:string|null;sampling_mode:string;delivery_mode:string;market_depth:string}[]};
export type SourceCredentialField = { id: string; label: string; secret?: boolean };
export type SourcePreset = {
  id: string;
  name: string;
  account_modes?: BrokerMode[];
  credential_fields?: SourceCredentialField[];
  operations?: ("quote" | "account_snapshot" | "account_reconcile" | "paper_submit" | "paper_order" | "paper_cancel")[];
};
export type SourceSnapshot = {connections:SourceConnection[];bundle_installations?:ClientBundleInstallation[];deviceID:string;presets?:SourcePreset[]};

export function brokerAccountRows(snapshot: SourceSnapshot | null, mode: BrokerMode) {
  const installations = new Map(
    (snapshot?.bundle_installations ?? []).map(item => [item.account_id, item]),
  );
  return (snapshot?.connections ?? []).flatMap(source => source.accounts
    .filter(account => account.mode === mode)
    .map(account => ({
      ...account,
      sourceName: source.name,
      provider: source.provider,
      bundle: installations.get(account.id),
    })));
}
export type SourceTransport = {request:(message:Record<string,unknown>)=>Promise<Record<string,any>>};

export const SOURCE_BRIDGE_VERSION = 1;

/** A device adapter owns credential validation and receives only selected modes. */
export function sourceCredentialPayload(
  preset: SourcePreset, modes: BrokerMode[],
  values: Partial<Record<BrokerMode, Record<string, unknown>>>,
) {
  return Object.fromEntries(modes.flatMap(mode => {
    const fields = (preset.credential_fields ?? []).flatMap(field => {
      const value = values[mode]?.[field.id];
      return typeof value === "string" && value !== "" ? [[field.id, value]] : [];
    });
    return fields.length ? [[mode, Object.fromEntries(fields)]] : [];
  }));
}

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
      const pending = this.transport.request(message);
      const nativeConfirmation = action === "install_connector" || action === "paper_submit";
      const result = nativeConfirmation ? await pending : await Promise.race([
        pending,
        new Promise<never>((_, reject) => {
          timer = setTimeout(() => reject(new Error("source_request_timeout")), 30000);
        }),
      ]);
      if(!result || typeof result!=="object" || result.success===false || result.status==="error")throw new Error(result?.code||"source_request_failed");
      return result;
    } finally {if(timer)clearTimeout(timer);}
  }
}
