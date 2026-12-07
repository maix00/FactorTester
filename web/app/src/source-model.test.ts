import test from "node:test";
import assert from "node:assert/strict";
import {sourceIdentity, sourceTitle, sourceCapability, sourceBundleTitle, sourceMemberTitle, bookTypes} from "./source-model.ts";
test("source identity and capability keep provider snapshot and current-service scope separate", () => {
 assert.equal(sourceIdentity({family_id:"family",id:"member"}),"family");
 assert.equal(sourceTitle({family_name:"Rates"}),"Rates");
 const snapshot={adapter_available:false,supported_book_types:[]};
 const service={market_data_sources:{members:[{member_key:"M",adapter_available:true},{member_key:"other",supported_book_types:["L3_MBO"]}]}};
 assert.equal(sourceCapability({id:"M",nautilus_capability:snapshot},service).value,snapshot);
 assert.equal(sourceCapability({id:"M"},service).origin,"service");
 assert.equal(sourceCapability({id:"absent"},service).origin,"missing");
 assert.deepEqual(bookTypes({simulated_venue_config:{fields:[{path:"book_type",options:[{value:"L1_MBP"},"L2_MBP"]}]}}),["L1_MBP","L2_MBP"]);
});

test("Bundle and member labels localize independently with stable fallbacks",()=>{
 const member={id:"LocalCNFuturesMIN1",label:"Legacy member",nautilus_capability:{bundle_id:"Local",bundle_label:"服务器本地历史数据",bundle_labels:{zh:"服务器本地历史数据",en:"Server-local historical data"},member_labels:{zh:"连续期货行情（分钟）",en:"Continuous futures signals (minute)"}}};
 assert.equal(sourceBundleTitle(member,"zh-Hans"),"服务器本地历史数据");
 assert.equal(sourceBundleTitle(member,"en-US"),"Server-local historical data");
 assert.equal(sourceMemberTitle(member,"en-US"),"Continuous futures signals (minute)");
 assert.equal(sourceMemberTitle({id:"x",label:"Fallback"},"en"),"Fallback");
});

test("current Bundle capabilities are used only when they match the source snapshot identity",()=>{
 const snapshot={bundle_id:"Local",bundle_version:"2",bundle_content_fingerprint:"sha256:abc",member_labels:{en:"Local member"}};
 const current={member_key:"M",bundle_id:"Local",bundle_version:"2",bundle_content_fingerprint:"sha256:abc",bundle_data_columns:[{key:"close_adjusted"}]};
 const exact=sourceCapability({id:"M",nautilus_capability:snapshot},{market_data_sources:{members:[current]}});
 assert.equal(exact.origin,"service");assert.equal(exact.value,current);
 const other=sourceCapability({id:"M",nautilus_capability:snapshot},{market_data_sources:{members:[{...current,bundle_content_fingerprint:"sha256:different"}]}});
 assert.equal(other.origin,"snapshot");assert.equal(other.value,snapshot);
});
