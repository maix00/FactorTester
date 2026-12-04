import assert from 'node:assert/strict';
import test from 'node:test';
import {AssistedPageDocuments,type AssistedPage} from './assisted-page-documents.ts';
import {AssistanceApplications} from './assistance-applications.ts';
import {AssistantContextPublisher} from './assistant-context-publisher.ts';
const page=(id:string):AssistedPage=>({tab_id:id,kind:'test_configuration',assistance:{schema_version:1,page_kind:'test_configuration',view:{workspace_id:'w'},navigation:{schema_version:1,root_id:'p',nodes:{p:{id:'p',kind:'plan',children:[]}}},document_schema:{type:'object'},document:{value:1},revision:0}});
const validate=(value:Record<string,unknown>)=>{if(typeof value.value!=='number')throw Error('invalid document');};
test('background application stages; parked tab restores exactly once; stale and closed targets reject',()=>{
  const pages=new AssistedPageDocuments();let writes:unknown[]=[];
  const adapter={read:()=>({value:1}),validate,write:(v:Record<string,unknown>)=>{writes.push(v);}};
  pages.register(page('a'),adapter,true);pages.register(page('b'),adapter,false);
  assert.equal(pages.apply({sequence:1,tab_id:'b',expected_revision:0,document:{value:2}}),1);
  assert.deepEqual(writes,[]);pages.park('b');
  pages.apply({sequence:2,tab_id:'b',expected_revision:1,document:{value:3}});
  pages.register(page('b'),adapter,true);assert.deepEqual(writes,[{value:3}]);
  pages.activate('b',true);assert.equal(writes.length,1);
  assert.throws(()=>pages.apply({sequence:3,tab_id:'b',expected_revision:0,document:{value:4}}),/revision conflict/);
  assert.throws(()=>pages.apply({sequence:3,tab_id:'b',expected_revision:2,document:{value:'bad'}}),/invalid/);
  const snapshot=pages.snapshot();snapshot.tabs[0].assistance.document.value=99;assert.equal(pages.snapshot().tabs[0].assistance.document.value,1);
  pages.close('b');assert.throws(()=>pages.apply({sequence:3,tab_id:'b',expected_revision:2,document:{value:4}}),/closed/);
  pages.register(page('b'),adapter,true);assert.throws(()=>pages.apply({sequence:4,tab_id:'b',expected_revision:2,document:{value:4}}),/revision conflict/);
});
test('lost acknowledgment retries exact result without applying again and preserves workspace scope',async()=>{
  const pages=new AssistedPageDocuments();let writes=0,fail=true;const acknowledgments:any[]=[];
  pages.register(page('a'),{read:()=>({value:1}),validate,write:()=>{writes++;}},true);
  const applications=new AssistanceApplications(async(url,options)=>{
    if(options?.method==='POST'){
      const body=JSON.parse(String(options.body));acknowledgments.push(body);
      assert.equal(body.profile_id,'profile-a');assert.equal(body.workspace_id,'issued-a');
      if(fail){fail=false;throw Error('lost response');}return {success:true};
    }
    const query=new URL(url,'http://localhost').searchParams;assert.equal(query.get('workspace_id'),'issued-a');
    return {applications:Number(query.get('after'))===0?[{sequence:1,tab_id:'a',expected_revision:0,document:{value:2}}]:[]};
  },'profile-a','issued-a',pages);
  await assert.rejects(applications.poll(),/lost/);await applications.poll();assert.equal(writes,1);
  assert.deepEqual(acknowledgments[0],acknowledgments[1]);applications.close();
});
test('current publisher sends all page documents, selected tab and clears them on close',async()=>{
  const requests:any[]=[];
  const publisher=new AssistantContextPublisher(async(url,options)=>{
    if(options?.method==='DELETE'){requests.push({url});return {};}
    const body=JSON.parse(String(options?.body));requests.push(body);return {page:body.workspace.tabs.find((tab:any)=>tab.tab_id===body.tab_id)};
  },'self','issued');
  publisher.setPages([page('a'),page('b')],'b');await publisher.ready();
  assert.equal(requests.at(-1).tab_id,'b');assert.equal(requests.at(-1).workspace.tabs.length,2);
  assert.deepEqual(requests.at(-1).workspace.tabs[0].assistance.document,{value:1});
  await publisher.close();assert.equal(requests.filter(item=>item.url).length,2);
});
test('background application remains queued until the active adapter imports it',async()=>{
  const pages=new AssistedPageDocuments();let writes=0;const acks:any[]=[];
  pages.register(page('b'),{read:()=>({value:1}),validate,write:()=>{writes++;}},false);
  let delivered=false;
  const applications=new AssistanceApplications(async(url,options)=>{
    if(options?.method==='POST'){acks.push(JSON.parse(String(options.body)));return {};}
    const values=delivered?[]:[{sequence:1,tab_id:'b',expected_revision:0,document:{value:2}}];delivered=true;return {applications:values};
  },'self','issued',pages);
  await applications.poll();await applications.poll();assert.equal(writes,0);assert.equal(acks.length,0);
  pages.activate('b',true);await applications.poll();assert.equal(writes,1);assert.equal(acks.length,1);assert.equal(acks[0].success,true);
  applications.close();
});
test('background restore revalidates current schema and keeps the original draft on rejection',()=>{
  const pages=new AssistedPageDocuments();let allowed=true,writes=0;
  const adapter={read:()=>({value:1}),validate:()=>{if(!allowed)throw Error('schema changed');},write:()=>{writes++;}};
  pages.register(page('a'),adapter,false);
  const revision=pages.apply({sequence:1,tab_id:'a',expected_revision:0,document:{value:2}});
  allowed=false;
  assert.doesNotThrow(()=>pages.activate('a',true));
  assert.equal(writes,0);
  assert.throws(()=>pages.applicationState('a',revision),/schema changed/);
  assert.deepEqual(pages.snapshot().tabs[0].assistance.document,{value:1});
});
