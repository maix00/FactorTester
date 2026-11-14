"""Rendered category composition and refresh flows against isolated API fixtures.

Browser plugin is not available. Uses the repository GTHT Playwright runtime and
installed Chrome; it never connects to a live Manager.
"""
import json
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "web/app"
KNOWN_ANTD_REACT19_NOTICE = "Warning: [antd: compatible] antd v5 support React is 16 ~ 18."


def _browser_fixture(tmp_path):
    imports = {
        "REACT": APP / "node_modules/react/index.js",
        "DOM": APP / "node_modules/react-dom/client.js",
        "COMPOSER": APP / "src/components/category-composition-editor.tsx",
        "CATALOG": APP / "src/pages/catalog.tsx",
        "FUNCTION_PAGE": APP / "src/components/function-page.tsx",
        "INSTANCE": APP / "src/page-instance.ts",
        "THEME": APP / "src/components/app-theme.tsx",
        "I18N": APP / "src/i18n.ts",
        "CSS": APP / "src/shell.css",
    }
    source = r'''
import React from @REACT@; import {createRoot} from @DOM@;
import {CategoryCompositionEditor} from @COMPOSER@; import {CatalogPage} from @CATALOG@;
import {FunctionPage} from @FUNCTION_PAGE@;
import {PageInstanceProvider} from @INSTANCE@; import {AppTheme} from @THEME@; import @I18N@; import @CSS@;
const mode=new URLSearchParams(location.search).get('mode')||'compose';
const existing=new URLSearchParams(location.search).get('existing')==='1';
const categories=[
 {id:'asset',alias:'资产',title_zh:'资产',composable:true,source_managed:false,items:[{label:'品种',paths:['Product/Asset']} ]},
 {id:'region',alias:'地区',title_zh:'地区',composable:true,source_managed:false,items:[{label:'国内',paths:['Product/Region']} ]},
 {id:'blocked',alias:'不可组合',title_zh:'不可组合',composable:false,source_managed:false,items:[]},
 ...(existing?[{id:'composite',alias:'资产×地区',title_zh:'资产×地区',composable:true,is_composite:true,parent_category_ids:['asset','region'],source_managed:false,items:[{label:'当前项',paths:['Product/Current']}]}]:[]),
];
window.calls=[];window.saved=[];
window.fetch=async(input,options={})=>{
 const url=new URL(String(input),location.origin),method=options.method||'GET';
 const entry={path:url.pathname,method,body:options.body?JSON.parse(options.body):null};window.calls.push(entry);
 let value={success:true};
 if(url.pathname==='/api/product-library/categories'&&method==='GET') value={success:true,categories};
 else if(url.pathname==='/api/product-library/categories/composite'&&method==='POST'){
  value={success:true,category:{id:'new-composite',alias:'组合分类',title_zh:'组合分类',is_composite:true,parent_category_ids:entry.body.category_ids,items:[]}};
 }
 else if(url.pathname==='/api/product-library/categories/composite/refresh'&&method==='POST'){
  value={success:true,category:{...categories.find(item=>item.id==='composite'),items:[{label:'更新项',paths:['Product/Updated']} ]}};
 }
 return new Response(JSON.stringify(value),{headers:{'Content-Type':'application/json'}});
};
function Demo(){
 return <AppTheme>{mode==='catalog'
  ? <PageInstanceProvider value={{id:'category-test',pageId:'products',mobile:false,args:{section:'categories'},open:()=>{}}}><CatalogPage domain="products"/></PageInstanceProvider>
  : <FunctionPage title="组合两个产品分类"><main style={{maxWidth:900,margin:'20px auto',padding:16}}><CategoryCompositionEditor onSaved={value=>window.saved.push(value)} onCancel={()=>{}}/></main></FunctionPage>}
 </AppTheme>;
}
createRoot(document.getElementById('root')).render(<Demo/>);
'''
    for name, path in imports.items():
        source = source.replace(f"@{name}@", json.dumps(str(path)))
    harness = tmp_path / "harness.tsx"
    harness.write_text(source)
    subprocess.run(
        [str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle", "--format=iife",
         f"--outfile={tmp_path / 'harness.js'}"],
        cwd=APP,
        check=True,
        capture_output=True,
        text=True,
    )
    (tmp_path / "index.html").write_text(
        '<title>Category composition QA</title><meta name="viewport" '
        'content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/harness.css">'
        '<div id="root"></div>'
        '<script src="/harness.js"></script>'
    )
    (tmp_path / "favicon.ico").write_bytes(b"")
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def _select_category(page, label):
    page.locator(f'.ant-select-item-option:visible[title="{label}"]').last.click()


def _capture_console_errors(page):
    errors = []

    def capture(message):
        if message.type == "error" and not message.text.startswith(KNOWN_ANTD_REACT19_NOTICE):
            errors.append(message.text)

    page.on("console", capture)
    return errors


@pytest.mark.parametrize("width", [1100, 390])
def test_composition_selects_distinct_categories_and_posts_only_ids(tmp_path, width):
    server, thread = _browser_fixture(tmp_path)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": width, "height": 800}, locale="zh-CN")
                page.set_default_timeout(7000)
                errors = []
                console_errors = _capture_console_errors(page)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
                assert page.title() == "Category composition QA"
                page.get_by_role("combobox", name="第一个分类", exact=True).click()
                _select_category(page, "资产")
                page.get_by_role("combobox", name="第二个分类", exact=True).click()
                _select_category(page, "地区")
                assert page.get_by_role("button", name="组合两个产品分类", exact=True).is_enabled()
                page.get_by_role("button", name="组合两个产品分类", exact=True).click()
                page.wait_for_function("window.saved.length===1")
                post = page.evaluate("window.calls.find(call=>call.method==='POST')")
                assert post["path"] == "/api/product-library/categories/composite"
                assert post["body"] == {"category_ids": ["asset", "region"]}
                assert page.evaluate("window.saved[0].id") == "new-composite"
                assert not page.evaluate("window.calls.some(call=>call.path.endsWith('/tree'))")
                assert not errors, errors
                assert not console_errors, console_errors
                assert page.locator("vite-error-overlay, #webpack-dev-server-client-overlay").count() == 0
                page.screenshot(path=str(tmp_path / f"category-composition-{width}.png"))
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_existing_composition_is_excluded_from_duplicate_submission(tmp_path):
    server, thread = _browser_fixture(tmp_path)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(locale="zh-CN")
                page.set_default_timeout(7000)
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html?existing=1")
                page.get_by_role("combobox", name="第一个分类", exact=True).click()
                _select_category(page, "资产")
                page.get_by_role("combobox", name="第二个分类", exact=True).click()
                _select_category(page, "地区")
                page.get_by_text("这两个分类已组合", exact=True).wait_for()
                assert page.get_by_role("button", name="组合两个产品分类", exact=True).is_disabled()
                assert page.evaluate("window.calls.filter(call=>call.method==='POST').length") == 0
                page.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_catalog_refreshes_composite_from_parent_categories(tmp_path):
    server, thread = _browser_fixture(tmp_path)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1100, "height": 800}, locale="zh-CN")
                page.set_default_timeout(7000)
                errors = []
                console_errors = _capture_console_errors(page)
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html?mode=catalog&existing=1")
                assert page.title() == "Category composition QA"
                page.get_by_role("button", name="资产×地区", exact=True).click()
                page.get_by_role("button", name="从父分类刷新", exact=True).click()
                page.get_by_text("更新项", exact=True).wait_for()
                assert page.evaluate(
                    "window.calls.some(call=>call.path==='/api/product-library/categories/composite/refresh'&&call.method==='POST')"
                )
                assert not errors, errors
                assert not console_errors, console_errors
                page.screenshot(path=str(tmp_path / "category-composition-refresh.png"))
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
