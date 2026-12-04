import { loadScript } from "../assets.ts";

export const AGENT_CHAT_ASSETS = [
  "runtime-controls.js",
  "protocol.js",
  "conversations.js",
  "event-source.js",
  "stream.js",
  "adapter.js",
  "transport.js",
  "mount.js",
].map(name => `/app-static/vendor/web-app/agent/chatkit/${name}`);

let pending: Promise<void> | null = null;

/** Load the small ChatKit bridge only when the React assistant is opened. */
export function loadAgentChatAssets(): Promise<void> {
  if (pending) return pending;
  pending = (async () => {
    for (const asset of AGENT_CHAT_ASSETS) await loadScript(asset);
  })().catch(error => {
    pending = null;
    throw error;
  });
  return pending;
}
