"""Rendered React plan adapter through the current issued-workspace transport."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import subprocess
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "web/app"


def check_react_page_assistance(tmp_path):
    harness = tmp_path / "assisted-plan.tsx"
    harness.write_text(f'''
import React, {{useState}} from {json.dumps(str(APP / 'node_modules/react/index.js'))};
import {{createRoot}} from {json.dumps(str(APP / 'node_modules/react-dom/client.js'))};
import {{useAssistedPlan}} from {json.dumps(str(APP / 'src/configuration/use-assisted-plan.ts'))};
import {{createDraft}} from {json.dumps(str(APP / 'src/configuration/draft.ts'))};
import {{AssistantWorkspaceSession}} from {json.dumps(str(APP / 'src/assistant-workspace.ts'))};
const f=window.fixture={{workspace:null,applications:[],acks:[],saves:0,runs:0}};
const schema={{type:'object',required:['value'],additionalProperties:false,properties:{{value:{{type:'number'}}}}}};
const request=async(url,options={{}})=>{{
 const body=options.body?JSON.parse(options.body):{{}};
 if(url.endsWith('/workspaces')&&options.method==='POST')return {{workspace_id:'synthetic-issued-workspace'}};
 if(url.endsWith('/publish')){{f.workspace=body.workspace;return {{page:body.workspace.tabs.find(t=>t.tab_id===body.tab_id)}};}}
 if(url.includes('/applications?'))return {{applications:f.applications.splice(0)}};
 if(url.endsWith('/acknowledge')){{f.acks.push(body);return {{success:true}};}}
 if(options.method==='DELETE')return {{success:true}};
 throw Error('unexpected request '+url);
}};
function Plan({{id,active}}){{const [draft,setDraft]=useState(()=>createDraft({{value:1}},7));
 useAssistedPlan(id,active,'workspace-'+id,draft,schema,setDraft);
 return <section hidden={{!active}}><label>{{id}}<textarea aria-label={{id}} value={{draft.text}} onChange={{e=>setDraft(d=>({{...d,text:e.target.value,source:'json'}}))}}/></label></section>;}}
function App(){{const [active,setActive]=useState('a'),[b,setB]=useState(true);window.activate=setActive;window.closeB=()=>setB(false);
 return <><h1>TradeResearch plan drafts</h1><button onClick={{()=>setActive('a')}}>A</button><button onClick={{()=>setActive('b')}}>B</button><Plan id="a" active={{active==='a'}}/>{{b?<Plan id="b" active={{active==='b'}}/>:null}}</>;}}
createRoot(document.getElementById('root')!).render(<App/>);
window.queue=(tab,document,expected)=>{{const p=f.workspace.tabs.find(t=>t.tab_id===tab);
 f.applications.push({{sequence:f.acks.length+1,tab_id:tab,expected_revision:expected??p.assistance.revision,document}});}};
window.ready=AssistantWorkspaceSession.open(request,'self').then(s=>{{window.session=s;return s.ready();}});
''', encoding="utf-8")
    subprocess.run([str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle", "--format=iife",
                    "--target=es2020", f"--outfile={tmp_path / 'assisted-plan.js'}"], cwd=APP,
                   check=True, capture_output=True, text=True)
    (tmp_path / "index.html").write_text('<link rel="icon" href="data:,"><title>TradeResearch draft assistance</title><div id="root"></div><script src="assisted-plan.js"></script>')
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda message: errors.append(message.text) if message.type in {"warning", "error"} else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
                page.evaluate("ready")
                page.wait_for_function("fixture.workspace?.tabs.length === 2")
                assert page.title() == "TradeResearch draft assistance"
                page.evaluate("queue('b',{value:2})")
                page.wait_for_function("fixture.workspace.tabs.find(t=>t.tab_id==='b').assistance.document.value===2")
                assert page.evaluate("fixture.acks.length") == 0
                assert json.loads(page.get_by_label("b", exact=True).input_value()) == {"value": 1}
                page.get_by_role("button", name="B", exact=True).click()
                page.wait_for_function("JSON.parse(document.querySelector('[aria-label=b]').value).value===2")
                page.wait_for_function("fixture.acks.length === 1")
                assert page.evaluate("fixture.acks[0].success") is True
                page.get_by_role("button", name="A", exact=True).click()
                page.get_by_role("button", name="B", exact=True).click()
                assert json.loads(page.get_by_label("b", exact=True).input_value()) == {"value": 2}
                page.evaluate("queue('b',{value:3},0)")
                page.wait_for_function("fixture.acks.length === 2")
                assert page.evaluate("fixture.acks[1].success") is False
                assert "revision conflict" in page.evaluate("fixture.acks[1].error")
                page.evaluate("queue('b',{value:'invalid'})")
                page.wait_for_function("fixture.acks.length === 3")
                assert page.evaluate("fixture.acks[2].success") is False
                assert json.loads(page.get_by_label("b", exact=True).input_value()) == {"value": 2}
                page.evaluate("closeB()")
                page.wait_for_function("fixture.workspace.tabs.length === 1")
                assert page.evaluate("fixture.saves") == 0
                assert page.evaluate("fixture.runs") == 0
                page.screenshot(path=str(tmp_path / "assisted-plan.png"))
                page.evaluate("session.close()")
                assert not errors
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
