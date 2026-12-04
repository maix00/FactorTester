import assert from 'node:assert/strict';
import {test} from 'node:test';
import {factorParameterValues,parameterDefaults,factorSourceKey,parameterLabel,dataColumnOptionLabel} from './factor-parameters.ts';
test('typed and JSON parameter views preserve nested frozen identities and falsy values',()=>{
 const nested={ref:'factor:v2:inner',params:{N:'250d'}};
 const values=factorParameterValues([{alias:'N',value:0},{alias:'reverse',value:false},{alias:'Child',value:nested}]);
 assert.deepEqual(values,{N:0,reverse:false,Child:nested});
 assert.equal(values.Child,nested);
 assert.deepEqual(factorParameterValues(JSON.parse(JSON.stringify(values))),values);
});
test('factor parameter projections retain source-qualified column values',()=>{
 const column={schema_version:1,column_key:'close-adjusted',factor_name_token:'CA',bundle_id:'tiger',member_id:'daily',installation_ref:'install:node-a',node_id:'node-a',product_ref:'product:RB',bundle_version:'3.2.1',bundle_fingerprint:'sha256:test',authority:'manager:a',value_type:'price',source_column:'adj_close'};
 assert.deepEqual(factorParameterValues([{alias:'P',value:'CA',value_ref:column}]),{P:column});
});
test('only declared defaults are filled; no invented parameters',()=>{
 assert.deepEqual(parameterDefaults([{alias:'N',default_value:'20d'},{alias:'Child',default_value:null},{alias:'B',default_value:false}]),{N:'20d',B:false});
});
test('editing uses the family source owner instead of the factor registration owner',()=>{
 assert.equal(factorSourceKey({factor_family_alias:'Alpha',source:'public',owner_username:'alice'}),'public:Alpha');
 assert.equal(factorSourceKey({factor_family_alias:'Alpha',factor_owner_ref:'principal:bob',owner_username:'alice'}),'bob:Alpha');
});

test('old runtime parameter names never expose UUIDs as field labels',()=>{
 assert.equal(parameterLabel({alias:'N',name:'N:'+'a'.repeat(32)}),'N');
 assert.equal(parameterLabel({alias:'N',name:'Window'}),'Window');
});

test('source column options localize Bundle, member and column labels without merging identity',()=>{
 const ref={column_key:'close_adjusted',factor_name_token:'CA',bundle_id:'Local',member_id:'LocalCNFuturesMIN1',node_id:'node-a',product_ref:'Continuous/T'};
 const signal={value:ref,bundle_labels:{zh:'本地行情',en:'Local market data'},member_labels:{zh:'连续期货分钟',en:'Continuous futures minutes'},column_labels:{zh:'复权收盘价',en:'Adjusted close'}};
 const contract={...signal,value:{...ref,member_id:'LocalCNFuturesContractMIN1'},member_labels:{zh:'合约分钟',en:'Contract minutes'},column_labels:{zh:'合约复权收盘价',en:'Contract adjusted close'}};
 assert.equal(dataColumnOptionLabel(signal,'en-US'),'Adjusted close · Local market data · Continuous futures minutes · node-a · Continuous/T');
 assert.equal(dataColumnOptionLabel(signal,'zh-Hans'),'复权收盘价 · 本地行情 · 连续期货分钟 · node-a · Continuous/T');
 assert.notEqual(dataColumnOptionLabel(signal,'en'),dataColumnOptionLabel(contract,'en'));
});
