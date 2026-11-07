const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const loaded = [];
const requests = [];
const root = {dataset: {trAssetVersions: JSON.stringify({
  "compat/module-manifest.json": "manifest-v1",
  "compat/core/icons.js": "core-v1",
  "compat/profile/agent-chat.js": "chat-v1",
})}};

class Element {
  constructor(tag) { this.tag = tag; this.dataset = {}; }
  remove() { this.removed = true; }
}

const head = {
  append(node) {
    loaded.push(node.src || node.href);
    queueMicrotask(() => node.onload?.());
  },
};
global.window = global;
global.document = {
  head,
  querySelector: selector => selector === "[data-tr-web-app]" ? root : null,
  createElement: tag => new Element(tag),
};
global.fetch = async url => {
  requests.push(url);
  return {
    ok: true,
    json: async () => ({
      group_bundles: false,
      groups: {
        core: ["core/icons.js"],
        "profile-agent-chat": ["profile/agent-chat.js"],
      },
      group_dependencies: {core: [], "profile-agent-chat": ["core"]},
      group_styles: {},
    }),
  };
};

vm.runInThisContext(
  fs.readFileSync("static/vendor/web-app/compat/core/module-loader.js", "utf8"),
);

(async () => {
  await window.FTStaticLoader.loadGroups(["profile-agent-chat"]);
  assert.deepEqual(requests, [
    "/app-static/compat/module-manifest.json?v=manifest-v1",
  ]);
  assert.deepEqual(loaded, [
    "/app-static/compat/core/icons.js?v=core-v1",
    "/app-static/compat/profile/agent-chat.js?v=chat-v1",
  ]);

  await window.FTStaticLoader.loadGroups(["profile-agent-chat"]);
  assert.equal(requests.length, 1, "the compatibility manifest is fetched once");
  assert.equal(loaded.length, 2, "already loaded helpers are reused");
  await assert.rejects(
    window.FTStaticLoader.loadGroups(["retired-page"]),
    /not declared/,
  );
  console.log("COMPAT MODULE LOADER: React helper allowlist PASSED");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
