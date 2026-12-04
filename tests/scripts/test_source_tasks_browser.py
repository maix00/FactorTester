"""Browser plugin not available: real Chrome, scoped API fixtures, shared UI."""
import json
import os
import re
from functools import partial
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import subprocess
import threading
from playwright.sync_api import sync_playwright,expect

ROOT=Path(__file__).resolve().parents[2]
APP=ROOT/'web/app'


def test_source_tasks_controls_and_evidence_pagination(tmp_path):
    real=os.environ.get('TR_CLOSEOUT_BROWSER_INPUT')
    evidence=json.loads(Path(real).read_bytes())['current_rows']if real else [dict(product_ref=f'fixture:{i:03}',category='fixture',status='watch')for i in range(290)]
    (tmp_path/'evidence.json').write_text(json.dumps(evidence))
    harness=tmp_path/'fixture.tsx'
    template="""
import React,{useState} from REACT;
import {createRoot} from CLIENT;
import {SourceTasksPanel} from TASKS;
import {ResultView} from RESULT;
import {PageInstanceProvider} from PROVIDER;
import I18N;
import CSS;
function App(){const[open,setOpen]=useState(true);const[rows,setRows]=useState([]);React.useEffect(()=>{fetch('/evidence.json').then(r=>r.json()).then(setRows);},[]);return <PageInstanceProvider value={{id:'fixture',pageId:'jobs',args:{},mobile:innerWidth<600,open:(_page,args)=>{document.getElementById('opened')!.textContent=args.jobId;}}}><button onClick={()=>setOpen(true)}>Open source tasks</button><div id="opened"/>{open?<SourceTasksPanel onClose={()=>setOpen(false)}/>:null}<section aria-label="Evidence"><ResultView value={rows}/></section></PageInstanceProvider>;}
createRoot(document.getElementById('root')!).render(<App/>);
"""
    for key,path in {'REACT':'node_modules/react/index.js','CLIENT':'node_modules/react-dom/client.js','TASKS':'src/components/source-tasks.tsx','RESULT':'src/components/result-view.tsx','PROVIDER':'src/page-instance.ts','I18N':'src/i18n.ts','CSS':'src/shell.css'}.items():
        template=template.replace(key,json.dumps(str(APP/path)))
    harness.write_text(template)
    subprocess.run([str(APP/'node_modules/.bin/esbuild'),str(harness),'--bundle','--minify',f'--outfile={tmp_path}/fixture.js'],check=True,capture_output=True)
    (tmp_path/'app').write_text('<title>Source tasks acceptance</title><meta name="viewport" content="width=device-width"><link rel="icon" href="data:,"><link rel="stylesheet" href="/fixture.css"><div id="root"></div><script src="/fixture.js"></script>')
    class Handler(SimpleHTTPRequestHandler):
        extensions_map={**SimpleHTTPRequestHandler.extensions_map,'':'text/html'}
        def log_message(self,*_):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever,daemon=True).start()
    offer=dict(task_ref='source-task:fixture',task_key='candidate-monitor',label='八类候选监控',timezone='Asia/Taipei',service_port=8000,installation=dict(bundle_id='fund-research',node_id='source-owner',installation_id='fixture-install'))
    try:
        with sync_playwright()as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            try:
                for width in (1280,390):
                    page=browser.new_page(viewport=dict(width=width,height=900),timezone_id='America/New_York')
                    errors=[];posts=[];plans=[]
                    page.on('pageerror',lambda error:errors.append(str(error)))
                    page.on('console',lambda msg:errors.append(msg.text)if msg.type=='error'else None)
                    page.add_init_script("localStorage.setItem('tr.language','zh')")
                    def api(route):
                        path=route.request.url.split('/api/test-authoring/source-tasks')[1]
                        if route.request.method=='GET':route.fulfill(json={'success':True,**({'tasks':[offer]}if not path else {'schedules':plans})});return
                        body=route.request.post_data_json;posts.append((path,body))
                        if path=='/runs':route.fulfill(status=202,json=dict(success=True,job_id='fixture-job',service_port=8000));return
                        if 'schedule_id'in body:plans[0]['enabled']=0
                        else:plans[:]=[dict(schedule_id='owned-plan',enabled=1,at_time=body['at_time'],last_job_id='',last_error='',selector={key:offer[key]for key in ('task_key','timezone','installation')})]
                        route.fulfill(json=dict(success=True,schedule_id='owned-plan'))
                    page.route('**/api/test-authoring/source-tasks**',api)
                    page.goto(f'http://127.0.0.1:{server.server_port}/app')
                    dialog=page.get_by_role('dialog')
                    expect(dialog.get_by_text('研究时区：Asia/Taipei',exact=False)).to_be_visible()
                    date=dialog.get_by_role('textbox',name='研究日期')
                    # Native date input is not a textbox in all Chromium versions.
                    date=dialog.locator('input[type=date]');expect(date).not_to_have_value('')
                    date.fill('2026-12-03')
                    dialog.locator('input[type=time]').fill('09:30')
                    dialog.get_by_role('button',name='保存每日计划',exact=True).click()
                    expect(dialog.get_by_text('09:30 · Asia/Taipei',exact=True)).to_be_visible()
                    dialog.get_by_role('button',name=re.compile(r'暂\s*停')).click()
                    expect(dialog.get_by_text('已暂停',exact=True)).to_be_visible()
                    assert posts[1]==('/schedules',{'schedule_id':'owned-plan','enabled':False})
                    shots=os.environ.get('TR_SOURCE_TASK_SCREENSHOTS')
                    if shots:
                        Path(shots).mkdir(parents=True,exist_ok=True);page.screenshot(path=str(Path(shots)/f'tasks-{width}.png'),full_page=True)
                    dialog.get_by_role('button',name=re.compile(r'运\s*行')).click()
                    expect(page.locator('#opened')).to_have_text('fixture-job')
                    assert posts[-1]==('/runs',{'task_ref':offer['task_ref'],'as_of':'2026-12-03'})
                    table=page.get_by_role('region',name='Evidence')
                    expect(table.locator('tbody tr.ant-table-row')).to_have_count(20)
                    first=table.locator('tbody tr.ant-table-row').first.inner_text()
                    table.locator('.ant-pagination-item-2').click()
                    expect(table.locator('.ant-pagination-item-2')).to_have_class(__import__('re').compile('ant-pagination-item-active'))
                    assert table.locator('tbody tr.ant-table-row').first.inner_text()!=first
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
                    if shots:page.screenshot(path=str(Path(shots)/f'evidence-{width}.png'),full_page=True)
                    assert not errors,errors
                    page.close()
            finally:browser.close()
    finally:server.shutdown();server.server_close()
