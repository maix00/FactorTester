import assert from "node:assert/strict";
import test from "node:test";
import { AGENT_CHAT_ASSETS, loadAgentChatAssets } from "./chat-assets.ts";

type ScriptNode = { src: string; onload?: () => void; onerror?: () => void; remove: () => void };

test("React loads only the ordered Agent ChatKit bridge assets with content versions", async () => {
  const loaded: string[] = [];
  const versions = Object.fromEntries(AGENT_CHAT_ASSETS.map((path, index) => [
    path.slice("/app-static/".length), `asset-${index}`,
  ]));
  const previous = globalThis.document;
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: {
      querySelector: () => ({ dataset: { trAssetVersions: JSON.stringify(versions) } }),
      createElement: () => ({ src: "", remove() {} } as ScriptNode),
      head: { append(node: ScriptNode) {
        loaded.push(node.src);
        queueMicrotask(() => node.onload?.());
      } },
    },
  });
  try {
    await loadAgentChatAssets();
    assert.deepEqual(loaded, AGENT_CHAT_ASSETS.map((path, index) => `${path}?v=asset-${index}`));
    await loadAgentChatAssets();
    assert.equal(loaded.length, AGENT_CHAT_ASSETS.length, "loaded scripts are reused across mounts");
  } finally {
    Object.defineProperty(globalThis, "document", { configurable: true, value: previous });
  }
});
