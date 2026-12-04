import test from "node:test";
import assert from "node:assert/strict";
import { versionedAssetURL } from "./assets.ts";
test("shell and workers use per-file content identities without invalidating unchanged editor code",()=>{
 const path='/app-static/vendor/web-app/configuration-code.js';
 const first={'vendor/web-app/desktop.js':'desktop-one','vendor/web-app/configuration-code.js':'editor-one'};
 assert.equal(versionedAssetURL(path,first),path+'?v=editor-one');
 assert.equal(versionedAssetURL(path,{...first,'desktop.js':'desktop-two'}),versionedAssetURL(path,first));
 assert.equal(versionedAssetURL('/app-static/vendor/web-app/configuration-json-worker.js',{'vendor/web-app/configuration-json-worker.js':'worker'}),'/app-static/vendor/web-app/configuration-json-worker.js?v=worker');
});
test("asset versioning preserves explicit identities, other queries, and external URLs",()=>{
 assert.equal(versionedAssetURL('/app-static/vendor/web-app/agent/chatkit/protocol.js?feature=1#part',{'vendor/web-app/agent/chatkit/protocol.js':'agent'}),'/app-static/vendor/web-app/agent/chatkit/protocol.js?feature=1&v=agent#part');
 assert.equal(versionedAssetURL('/app-static/vendor/web-app/agent/chatkit/protocol.js?v=frozen',{}),'/app-static/vendor/web-app/agent/chatkit/protocol.js?v=frozen');
 assert.equal(versionedAssetURL('/vendor/web-app/agent/chatkit/protocol.js',{'vendor/web-app/agent/chatkit/protocol.js':'agent'}),'/vendor/web-app/agent/chatkit/protocol.js');
 assert.equal(versionedAssetURL('https://external.invalid/file.js',{}),'https://external.invalid/file.js');
 assert.equal(versionedAssetURL('/app-static/vendor/web-app/unknown.js',{}),'/app-static/vendor/web-app/unknown.js');
});
