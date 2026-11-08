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
 assert.equal(versionedAssetURL('/app-static/compat-static/core/shared-ui.js?feature=1#part',{'compat-static/core/shared-ui.js':'shared'}),'/app-static/compat-static/core/shared-ui.js?feature=1&v=shared#part');
 assert.equal(versionedAssetURL('/app-static/compat-static/core/shared-ui.js?v=frozen',{}),'/app-static/compat-static/core/shared-ui.js?v=frozen');
 assert.equal(versionedAssetURL('/compat-static/core/shared-ui.js',{'compat-static/core/shared-ui.js':'shared'}),'/compat-static/core/shared-ui.js');
 assert.equal(versionedAssetURL('https://external.invalid/file.js',{}),'https://external.invalid/file.js');
 assert.equal(versionedAssetURL('/app-static/vendor/web-app/unknown.js',{}),'/app-static/vendor/web-app/unknown.js');
});
