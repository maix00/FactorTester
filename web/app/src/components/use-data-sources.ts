import {useCallback, useEffect, useSyncExternalStore} from "react";
import {useAuth} from "../auth.tsx";
import {DataSourceBridge, SOURCE_BRIDGE_VERSION, dataSourceTransport, type SourceSnapshot} from "../data-source-bridge.ts";

type State = {snapshot: SourceSnapshot | null; error: string; loading: boolean; canInstall: boolean};
const empty: State = {snapshot: null, error: "", loading: false, canInstall: false};
const metadataActions = new Set(["list", "save", "probe", "attach", "detach", "remove", "install_connector"]);
const listeners = new Set<() => void>();
let state = empty;
let identityKey = "";
let generation = 0;
let client: DataSourceBridge | null = null;
let initializing: Promise<void> | null = null;
let metadataTail: Promise<unknown> = Promise.resolve();

function publish(next: State): void {
  state = next;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
    queueMicrotask(() => {
      if (listeners.size === 0) void initialize("");
    });
  };
}

function initialize(identity: string, force = false): Promise<void> {
  if (identityKey === identity && !force) return initializing ?? Promise.resolve();
  identityKey = identity;
  const active = ++generation;
  client = null;
  initializing = null;
  metadataTail = Promise.resolve();
  const transport = identity ? dataSourceTransport(window) : null;
  if (!transport) {
    publish(empty);
    return Promise.resolve();
  }

  const current = new DataSourceBridge(transport);
  publish({...empty, loading: true});
  initializing = (async () => {
    try {
      const capabilities = await current.request("capabilities");
      if (capabilities.schema_version !== SOURCE_BRIDGE_VERSION) {
        throw new Error("source_bridge_version_unsupported");
      }
      if (active !== generation) return;
      const value = await current.request("list");
      if (active !== generation) return;
      client = current;
      publish({snapshot: value as SourceSnapshot, error: "", loading: false, canInstall: capabilities.install_connector === true});
    } catch (reason) {
      if (active === generation) {
        publish({...empty, error: reason instanceof Error ? reason.message : "source_request_failed"});
      }
    } finally {
      if (active === generation) initializing = null;
    }
  })();
  return initializing;
}

async function perform(identity: string, action: string, payload: Record<string, unknown>) {
  if (identityKey !== identity || !client) throw new Error("source_session_changed");
  const current = client;
  const active = generation;
  const metadata = metadataActions.has(action);
  const run = async () => {
    if (active !== generation) throw new Error("source_session_changed");
    try {
      const value = await current.request(action, payload);
      if (active !== generation) throw new Error("source_session_changed");
      if (metadata && Array.isArray(value.connections)) {
        publish({...state, snapshot: value as SourceSnapshot, error: "", loading: false});
      }
      return value;
    } catch (reason) {
      if (metadata && active === generation) {
        publish({...state, error: reason instanceof Error ? reason.message : "source_request_failed"});
      }
      throw reason;
    }
  };
  if (!metadata) return run();
  const pending = metadataTail.then(run);
  metadataTail = pending.catch(() => undefined);
  return pending;
}

/** Share the private metadata projection only across pages for this identity. */
export function useDataSources() {
  const {session} = useAuth();
  const verified = session as (typeof session) & {keycloak_issuer?: string; keycloak_subject?: string};
  const identity = session?.username && !session.visitor_login
    ? JSON.stringify([window.location.origin, verified?.keycloak_issuer, verified?.keycloak_subject, session.username])
    : "";
  const value = useSyncExternalStore(subscribe, () => identityKey === identity ? state : empty, () => empty);
  useEffect(() => { void initialize(identity); }, [identity]);
  const request = useCallback(
    (action: string, payload: Record<string, unknown> = {}) => perform(identity, action, payload),
    [identity],
  );
  const reload = useCallback(() => { void initialize(identity, true); }, [identity]);
  return {...value, perform: request, reload};
}
