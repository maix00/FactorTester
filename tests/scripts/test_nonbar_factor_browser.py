"""Rendered non-Bar result regression using the shared production component.

Browser plugin not available; use existing Playwright/Chrome. An optional trusted
local retained artifact permits real-data visual QA without copying it into Git.
"""
import json
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import threading

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[2]
APP=ROOT/'web/app'


def test_nonbar_result_has_no_market_fetch_and_preserves_civil_dates(tmp_path):
    source,bundle=tmp_path/'view.tsx',tmp_path/'view.js'
    actual=os.environ.get('TR_UI_FACTOR_ARTIFACT')
    payload=json.loads(Path(actual).read_text()) if actual else {'series':[
        dict(product='synthetic:A',factor_alias='rank',dates=['2026-08-26','2026-12-01'],values=[1,2]),
        dict(product='synthetic:C',factor_alias='rank',dates=['2026-08-26','2026-12-01'],values=[2,1])]}
    payload={**payload,'input_kind':'research_columns'}
    source.write_text(f'''
import React from {json.dumps(str(APP/'node_modules/react/index.js'))};
import {{createRoot}} from {json.dumps(str(APP/'node_modules/react-dom/client.js'))};
import {{FactorResults}} from {json.dumps(str(APP/'src/components/factor-results.tsx'))};
import {{PageInstanceProvider}} from {json.dumps(str(APP/'src/page-instance.ts'))};
import {json.dumps(str(APP/'src/i18n.ts'))};
import {json.dumps(str(APP/'src/shell.css'))};
const mobile=innerWidth<600;
const result={json.dumps(payload,ensure_ascii=False)};
createRoot(document.getElementById('root')!).render(<PageInstanceProvider value={{{{id:'probe',pageId:'job',mobile,args:{{}},open:()=>{{}}}}}}><FactorResults result={{result}} job={{{{job_id:'isolated-factor'}}}} marketOverlay={{{{configuration:{{}}}}}} /></PageInstanceProvider>);
''')
    subprocess.run([str(APP/'node_modules/.bin/esbuild'),str(source),'--bundle','--format=iife','--target=es2020',f'--outfile={bundle}'],cwd=APP,check=True,capture_output=True,timeout=30)
    (tmp_path/'index.html').write_text('<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><title>TradeResearch retained factor QA</title><link rel="stylesheet" href="view.css"></head><body><main id="root" style="padding:16px"></main><script src="view.js"></script></body></html>')
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(SimpleHTTPRequestHandler,directory=str(tmp_path)))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(channel='chrome',headless=True,timeout=15000)
            for mobile in (False,True):
                context=browser.new_context(viewport={'width':390 if mobile else 1440,'height':844 if mobile else 900},timezone_id='America/New_York')
                page=context.new_page();errors=[];market=[]
                page.on('pageerror',lambda exc:errors.append(str(exc)))
                page.on('console',lambda msg:errors.append(msg.text) if msg.type=='error' else None)
                chart_source=(ROOT/'static/vendor/lightweight-charts/lightweight-charts.standalone.production.js').read_text()
                chart_source+=""";const originalChart=window.LightweightCharts.createChart;
window.LightweightCharts={...window.LightweightCharts,createChart:(host,options)=>{
window.__chartDateProbe=options.localization?.timeFormatter?.(Date.parse('2026-12-01')/1000);
return originalChart(host,options);}};"""
                page.route('**/app-static/vendor/lightweight-charts/*',lambda route:route.fulfill(body=chart_source,content_type='text/javascript'))
                page.route('**/api/market-data/**',lambda route:(market.append(route.request.url),route.abort()))
                page.goto(f'http://127.0.0.1:{server.server_port}/index.html')
                page.wait_for_selector('canvas',timeout=15000)
                assert page.evaluate('window.__chartDateProbe')==page.evaluate("new Intl.DateTimeFormat(document.documentElement.lang,{timeZone:'UTC'}).format(new Date('2026-12-01T00:00:00Z'))")
                assert page.title()=='TradeResearch retained factor QA'
                assert page.get_by_role('heading').count()>0
                assert not market, 'non-Bar result requested an OHLC market overlay'
                page.locator('.ant-select-selector').click(timeout=5000)
                page.locator('.ant-select-item-option').nth(1).click()
                assert page.locator('.ant-select-selection-item span[title]').get_attribute('title')==payload['series'][1]['product']
                page.keyboard.press('Escape')
                page.locator('.ant-select-dropdown').wait_for(state='hidden',timeout=5000)
                page.wait_for_selector('canvas')
                assert page.locator('[role=alert]').count()==0
                assert not errors,errors
                screenshots=os.environ.get('TR_UI_SCREENSHOTS')
                if screenshots:
                    target=Path(screenshots);target.mkdir(parents=True,exist_ok=True)
                    page.screenshot(path=str(target/('fund-mobile.png' if mobile else 'fund-desktop.png')),full_page=True)
                context.close()
            browser.close()
    finally:
        server.shutdown();thread.join(timeout=3);server.server_close()
