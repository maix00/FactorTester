"""Actual standalone renderer regression probes; synthetic prices, no API/Job claim."""
from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import os

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = Path(os.environ.get('TR_CHART_COMPAT_ASSET', str(ROOT / 'static/vendor/lightweight-charts/lightweight-charts.standalone.production.js')))
HTML = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>TradeResearch chart compatibility</title><link rel="icon" href="data:,">
<style>body{margin:0;background:#f5f7fa;color:#233047;font:14px system-ui}main{margin:16px auto;max-width:1100px;padding:0 12px}h1{font-size:18px}#chart{height:420px;background:white;border:1px solid #dce3ee}p{color:#68768b}button{font:inherit;border:1px solid #c9d5e5;border-radius:5px;background:white;padding:5px 12px}#version{float:right;color:#68768b}@media(max-width:600px){#chart{height:360px}main{margin-top:12px}h1{font-size:16px}}</style>
<main><span id="version"></span><h1>图表兼容性验证</h1><p>合成样本 · 不代表研究或交易结果</p><button id="reset">恢复范围</button><div id="chart" role="img" aria-label="兼容性图表"></div></main>
<script src="/lightweight.js"></script><script>
const L=LightweightCharts;document.querySelector('#version').textContent=L.version();
const day=n=>new Date(Date.UTC(2024,0,n)).toISOString().slice(0,10);
window.fixture={L,day,chart:L.createChart(document.querySelector('#chart'),{autoSize:true,localization:{locale:'zh-CN',dateFormat:'yyyy-MM-dd'},timeScale:{maxBarSpacing:10000,minBarSpacing:0.05},layout:{background:{color:'#ffffff'},textColor:'#52617a'}})};
window.addLine=(options={})=>fixture.chart.addSeries(L.LineSeries,{color:'#1677ff',lineWidth:2,...options});
document.querySelector('#reset').onclick=()=>fixture.chart.timeScale().fitContent();
window.settledFrames=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
</script></html>'''


@contextmanager
def chart_page(tmp_path, *, mobile=False):
    (tmp_path / 'index.html').write_text(HTML)
    (tmp_path / 'lightweight.js').write_bytes(LIBRARY.read_bytes())
    server = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chrome', headless=True)
            try:
                page = browser.new_page(viewport={'width':390,'height':844} if mobile else {'width':1280,'height':800},
                                        locale='zh-CN', timezone_id='Asia/Taipei', has_touch=mobile)
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.on('console', lambda message: errors.append(message.text) if message.type in {'error','warning'} else None)
                url = f'http://127.0.0.1:{server.server_port}/index.html'
                page.goto(url)
                assert page.url == url and page.title() == 'TradeResearch chart compatibility'
                assert page.get_by_role('heading', name='图表兼容性验证').is_visible()
                page.get_by_role('img', name='兼容性图表').locator('canvas').first.wait_for()
                yield page
                assert errors == []
            finally:
                browser.close()
    finally:
        server.shutdown(); server.server_close(); worker.join(timeout=2)


@pytest.mark.parametrize('invalid', ['2024-1-5', '2024/01/05'])
def test_production_business_days_require_iso_and_preserve_taipei_date(tmp_path, invalid):
    with chart_page(tmp_path) as page:
        result = page.evaluate('''invalid => {
          const line=addLine();line.setData([{time:'2024-01-05',value:5}]);
          const canonical=line.data()[0].time;
          let rejected=false;try{line.setData([{time:invalid,value:6}])}catch{rejected=true}
          return {canonical,rejected,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone};
        }''', invalid)
        assert result == {'canonical':'2024-01-05','rejected':True,'timezone':'Asia/Taipei'}


@pytest.mark.parametrize('mode', ['other-series-time','replace-whitespace','whitespace-update'])
def test_historical_update_does_not_overwrite_following_bar(tmp_path, mode):
    with chart_page(tmp_path) as page:
        result = page.evaluate('''mode => {
          const a=addLine(), b=addLine({color:'#059669'});
          a.setData([{time:'2024-01-01',value:10},...(mode==='replace-whitespace'?[{time:'2024-01-02'}]:[]),{time:'2024-01-03',value:30}]);
          b.setData([{time:'2024-01-02',value:20}]);
          a.update(mode==='whitespace-update'?{time:'2024-01-02'}:{time:'2024-01-02',value:15},true);
          fixture.chart.timeScale().fitContent();
          return {a:a.data().filter(p=>p.value!==undefined),b:b.data()};
        }''', mode)
        expected = [{'time':'2024-01-01','value':10}]
        if mode != 'whitespace-update':expected.append({'time':'2024-01-02','value':15})
        expected.append({'time':'2024-01-03','value':30})
        assert result == {'a':expected,'b':[{'time':'2024-01-02','value':20}]}
        page.evaluate('settledFrames()')
        if mode == 'replace-whitespace':page.screenshot(path=str(tmp_path/'historical-insertion.png'))


@pytest.mark.parametrize('mobile', [False, True])
def test_multiple_series_range_drag_and_append_keep_visible_anchor(tmp_path, mobile):
    with chart_page(tmp_path, mobile=mobile) as page:
        page.evaluate('''() => {
          const rows=Array.from({length:60},(_,i)=>({time:fixture.day(i+1),value:100+i%7}));
          fixture.a=addLine();fixture.a.setData(rows);fixture.a.setData(rows);
          fixture.b=addLine({color:'#059669'});fixture.b.setData(rows.map(p=>({...p,value:p.value-5})));
          fixture.chart.timeScale().fitContent();
        }''')
        page.evaluate('settledFrames()')
        assert page.evaluate('fixture.chart.timeScale().getVisibleLogicalRange() !== null')
        page.evaluate('fixture.chart.timeScale().setVisibleLogicalRange({from:20,to:20.4})')
        page.evaluate('settledFrames()')
        narrow = page.evaluate('fixture.chart.timeScale().getVisibleLogicalRange()')
        assert abs(narrow['from']-20) < .01 and abs(narrow['to']-20.4) < .01
        page.get_by_role('button',name='恢复范围').click();page.evaluate('settledFrames()')
        assert page.evaluate('fixture.chart.timeScale().getVisibleLogicalRange().to-fixture.chart.timeScale().getVisibleLogicalRange().from') > 40
        box = page.get_by_role('img',name='兼容性图表').bounding_box()
        x,y=box['x']+box['width']*.55,box['y']+box['height']*.45
        before=page.evaluate('fixture.chart.timeScale().getVisibleLogicalRange().from')
        page.mouse.move(x,y);page.mouse.down();page.mouse.move(x+60,y,steps=10)
        page.evaluate('settledFrames()')
        anchor = page.evaluate('fixture.chart.timeScale().timeToCoordinate(fixture.day(30))')
        page.evaluate('fixture.a.update({time:fixture.day(61),value:103})');page.evaluate('settledFrames()')
        after=page.evaluate('fixture.chart.timeScale().timeToCoordinate(fixture.day(30))')
        assert abs(after-anchor) <= 1
        page.mouse.up();page.evaluate('settledFrames()')
        assert abs(page.evaluate('fixture.chart.timeScale().getVisibleLogicalRange().from')-before) > .25
        if mobile:page.touchscreen.tap(x,y)
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert page.evaluate('fixture.a.data().length')==61
        page.screenshot(path=str(tmp_path/('mobile-chart.png' if mobile else 'desktop-chart.png')))


def test_curved_flat_segments_do_not_overshoot_rendered_neighbor_values(tmp_path):
    with chart_page(tmp_path) as page:
        page.evaluate('''() => {
          window.curves=[];const ctx=CanvasRenderingContext2D.prototype;
          const original=ctx.bezierCurveTo,move=ctx.moveTo,line=ctx.lineTo;
          ctx.moveTo=function(x,y){this.__last=[x,y];return move.call(this,x,y)};
          ctx.lineTo=function(x,y){this.__last=[x,y];return line.call(this,x,y)};
          ctx.bezierCurveTo=function(...v){curves.push({start:this.__last,v});this.__last=v.slice(4);return original.apply(this,v)};
          fixture.a=addLine({lineType:fixture.L.LineType.Curved,color:'#c026d3',priceLineVisible:false,crosshairMarkerVisible:false});
          fixture.a.setData([100,100,110,110,100,100].map((value,i)=>({time:fixture.day(i+1),value})));
          fixture.chart.timeScale().fitContent();
        }''')
        page.evaluate('settledFrames()')
        segments=page.evaluate('curves')
        assert segments, 'probe must observe actual canvas Bezier rendering'
        flat=[p for p in segments if abs(p['start'][1]-p['v'][5])<.01]
        assert flat
        for p in flat:
            assert abs(p['v'][1]-p['start'][1])<.01
            assert abs(p['v'][3]-p['start'][1])<.01
        for p in segments:
            low,high=sorted((p['start'][1],p['v'][5]))
            assert low-.01<=p['v'][1]<=high+.01 and low-.01<=p['v'][3]<=high+.01
        page.screenshot(path=str(tmp_path/'monotone-curve.png'))
