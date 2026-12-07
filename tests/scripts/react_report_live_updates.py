"""Current React reader live updates: lazy source-bound reads, parking and cleanup."""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import subprocess
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "web/app"


def check_react_report_reader_live_updates(tmp_path):
    harness = tmp_path / "live-reader.tsx"
    harness.write_text(f'''
import React, {{useState}} from {json.dumps(str(APP / 'node_modules/react/index.js'))};
import {{createRoot}} from {json.dumps(str(APP / 'node_modules/react-dom/client.js'))};
import {{ReportBranchReader}} from {json.dumps(str(APP / 'src/components/report-branch-reader.tsx'))};
import {{PageInstanceProvider}} from {json.dumps(str(APP / 'src/page-instance.ts'))};
import {json.dumps(str(APP / 'src/i18n.ts'))};
import {json.dumps(str(ROOT / 'static/vendor/web-app/base.css'))};
import {json.dumps(str(APP / 'src/shell.css'))};
const f=window.fixture={{generation:1,reads:[],chapters:[],fail:false}};
const source={{index:async()=>{{f.reads.push('owner-a/profile/report');if(f.fail)throw Error('offline');return {{generation:f.generation,chapters:[{{component_id:'c1',title:'第一章'}},{{component_id:'c2',title:'第二章'}}]}};}},
chapter:async(id)=>{{f.chapters.push(id);return {{components:[{{component_id:id,kind:'paragraph',body:`${{id}} revision ${{f.generation}}`}}]}};}}}};
function App(){{const [active,setActive]=useState(true),[mounted,setMounted]=useState(true);window.setActive=setActive;window.setMounted=setMounted;
return <PageInstanceProvider value={{{{id:'report-a',pageId:'research',mobile:false,args:{{}},active,open:()=>{{}}}}}}>
{{mounted?<ReportBranchReader target={{{{source_kind:'server',publication_id:'source-bound',owner_ref:'owner-a'}}}} source={{source}} initialChapterID="c2"/>:null}}</PageInstanceProvider>;}}
createRoot(document.getElementById('root')!).render(<App/>);
''', encoding="utf-8")
    subprocess.run([str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle", "--format=iife",
                    "--target=es2020", f"--outfile={tmp_path / 'live-reader.js'}"], cwd=APP,
                   check=True, capture_output=True, text=True)
    (tmp_path / "index.html").write_text('<link rel="icon" href="data:,"><title>TradeResearch report reader</title><link rel="stylesheet" href="live-reader.css"><div id="root"></div><script src="live-reader.js"></script>')
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                for width in (1440, 390):
                    page = browser.new_page(viewport={"width": width, "height": 900})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("console", lambda message: errors.append(message.text) if message.type in {"warning", "error"} else None)
                    page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
                    assert page.title() == "TradeResearch report reader"
                    page.get_by_text("c2 revision 1", exact=True).wait_for()
                    assert page.evaluate("fixture.chapters") == ["c2"]
                    page.evaluate("window.dispatchEvent(new Event('focus'))")
                    page.wait_for_function("fixture.reads.length === 2")
                    assert page.evaluate("fixture.chapters") == ["c2"]
                    page.evaluate("setActive(false)")
                    page.wait_for_timeout(50)
                    page.evaluate("fixture.generation=2;window.dispatchEvent(new Event('focus'))")
                    assert page.evaluate("fixture.reads.length") == 2
                    assert page.get_by_text("c2 revision 1", exact=True).is_visible()
                    page.evaluate("setActive(true)")
                    page.get_by_text("c2 revision 2", exact=True).wait_for()
                    assert page.evaluate("fixture.chapters") == ["c2", "c2"]
                    page.evaluate("fixture.fail=true;window.dispatchEvent(new Event('focus'))")
                    page.get_by_text("offline", exact=True).wait_for()
                    page.evaluate("fixture.fail=false;window.dispatchEvent(new Event('focus'))")
                    page.get_by_text("c2 revision 2", exact=True).wait_for()
                    assert set(page.evaluate("fixture.reads")) == {"owner-a/profile/report"}
                    assert set(page.evaluate("fixture.chapters")) == {"c2"}
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.screenshot(path=str(tmp_path / f"report-live-{width}.png"))
                    page.evaluate("setMounted(false)")
                    page.wait_for_function("!document.querySelector('.tr-report-reading')")
                    count = page.evaluate("fixture.reads.length")
                    page.evaluate("window.dispatchEvent(new Event('focus'))")
                    assert page.evaluate("fixture.reads.length") == count
                    assert not errors
                    page.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
