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
from urllib.parse import parse_qsl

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
        "EDITOR": APP / "src/components/category-editor.tsx",
        "CATALOG": APP / "src/pages/catalog.tsx",
        "FUNCTION_PAGE": APP / "src/components/function-page.tsx",
        "INSTANCE": APP / "src/page-instance.ts",
        "THEME": APP / "src/components/app-theme.tsx",
        "I18N": APP / "src/i18n.ts",
        "CSS": APP / "src/shell.css",
        "OBJECT_REF_PROVIDER": APP / "src/components/object-reference-provider.tsx",
        "OBJECT_REF": APP / "src/components/object-reference.tsx",
    }
    source = r'''
import React from @REACT@; import {createRoot} from @DOM@;
import {CategoryCompositionEditor} from @COMPOSER@; import {CategoryEditor} from @EDITOR@; import {CatalogPage} from @CATALOG@;
import {FunctionPage} from @FUNCTION_PAGE@;
import {PageInstanceProvider} from @INSTANCE@; import {AppTheme} from @THEME@; import {ObjectReferenceProvider} from @OBJECT_REF_PROVIDER@; import {ObjectReference} from @OBJECT_REF@; import @I18N@; import @CSS@;
const mode=new URLSearchParams(location.search).get('mode')||'compose';
const existing=new URLSearchParams(location.search).get('existing')==='1';
const categories=[
 {id:'asset',alias:'资产',title_zh:'资产',composable:true,source_managed:false,items:[{label:'品种',paths:['Product/Asset']} ]},
 {id:'region',alias:'地区',title_zh:'地区',composable:true,source_managed:false,items:[{label:'国内',paths:['Product/Region']} ]},
 {id:'blocked',alias:'不可组合',title_zh:'不可组合',composable:false,source_managed:false,items:[]},
 {id:'official-futures',alias:'官方期货',title_zh:'官方期货',composable:false,source_managed:true,kind:'source',editability:{category_title:'super_admin'},source_ids:['bundle-a'],items:[{label:'官方',paths:['Product/Futures']} ]},
 {id:'user-futures',alias:'我的期货',title_zh:'我的期货',composable:true,source_managed:false,kind:'user',owner_ref:'user:alice',source_ids:['bundle-a','bundle-b'],path_sources:[{path:'Product/Futures/CNFutures',source_ids:['bundle-a','bundle-b']}],items:[{label:'国内期货',paths:['Product/Futures/CNFutures']} ]},
 ...(existing?[{id:'composite',alias:'资产×地区',title_zh:'资产×地区',composable:true,is_composite:true,parent_category_ids:['asset','region'],source_managed:false,items:[{label:'当前项',paths:['Product/Current']}]}]:[]),
];
const groups=[{id:'rates',group_ref:'product-group:rates',name:'国债产品组',owner_ref:'user:alice',current_revision_ref:'product-group-revision:r2',paths:['Product/Futures/CNFutures','-Product/Futures/CNFutures/_products/EXCLUDED'],path_sources:[{path:'Product/Futures/CNFutures',source_ids:['bundle-a','bundle-b']},{path:'Product/Futures/CNFutures/_products/EXCLUDED',source_ids:['bundle-b']}]}];
const products=Array.from({length:36},(_,index)=>({name:`P${String(index+1).padStart(3,'0')}`,code:`P${String(index+1).padStart(3,'0')}`,desc:`Product ${index+1}`,exchange:'SHFE',product_path:`Product/Futures/CNFutures/_products/P${index+1}`,source_ids:index===0?['bundle-a','bundle-b']:index%2?['bundle-a']:['bundle-b']}));
window.calls=[];window.saved=[];
window.fetch=async(input,options={})=>{
 const url=new URL(String(input),location.origin),method=options.method||'GET';
 const entry={path:url.pathname,method,body:options.body?JSON.parse(options.body):null};window.calls.push(entry);
 entry.search=url.search;
 let value={success:true};
 if(url.pathname==='/api/product-library/categories'&&method==='GET') value={success:true,categories};
 else if(url.pathname==='/api/product-library/products'&&method==='GET'){
  let matching=products;
  const groupRef=url.searchParams.get('group_ref');
  const selectedSource=url.searchParams.get('data_source');
  const search=url.searchParams.get('query')||'';
  if(groupRef&&groupRef!=='product-group:rates')matching=[];
  if(selectedSource)matching=matching.filter(row=>row.source_ids.includes(selectedSource));
  if(search)matching=matching.filter(row=>`${row.name} ${row.desc}`.toLowerCase().includes(search.toLowerCase()));
  const page=Number(url.searchParams.get('page')||1),limit=Number(url.searchParams.get('limit')||25),start=(page-1)*limit;
  value={success:true,products:matching.slice(start,start+limit),total:matching.length,page,limit};
 }
 else if(url.pathname==='/api/product-library/product-groups'&&method==='GET') value={success:true,groups};
 else if(decodeURIComponent(url.pathname)==='/api/product-library/product-groups/product-group:rates'&&method==='GET') value={success:true,group:groups[0]};
 else if(decodeURIComponent(url.pathname)==='/api/product-library/product-groups/product-group:rates/revisions'&&method==='GET') value={success:true,revisions:[{revision_ref:'product-group-revision:r2',revision_number:2,created_at:1800000000},{revision_ref:'product-group-revision:r1',revision_number:1,created_at:1790000000}],offset:0,limit:20,has_more:false};
 else if(decodeURIComponent(url.pathname)==='/api/product-library/product-groups/product-group:rates/revisions/product-group-revision:r2'&&method==='GET') value={success:true,revision_manifest:{revision_ref:'product-group-revision:r2'},object_definition:{name:'国债产品组快照',selection_paths:['Product/Futures/CNFutures']}};
 else if(url.pathname==='/api/product-library/categories/composite'&&method==='POST'){
  value={success:true,category:{id:'new-composite',alias:'组合分类',title_zh:'组合分类',is_composite:true,parent_category_ids:entry.body.category_ids,items:[]}};
 }
 else if(url.pathname==='/api/product-library/categories/composite/refresh'&&method==='POST'){
  value={success:true,category:{...categories.find(item=>item.id==='composite'),items:[{label:'更新项',paths:['Product/Updated']} ]}};
 }
 else if(url.pathname==='/api/product-library/categories/official-futures'&&method==='PUT'){
  value={success:true,category:{...categories.find(item=>item.id==='official-futures'),alias:entry.body.name,title_zh:entry.body.name}};
 }
 return new Response(JSON.stringify(value),{headers:{'Content-Type':'application/json'}});
};
function Demo(){
 return <AppTheme>{mode==='source-edit'
  ? <FunctionPage title="编辑数据源分类"><main style={{maxWidth:900,margin:'20px auto',padding:16}}><CategoryEditor category={categories.find(item=>item.id==='official-futures')} onSaved={value=>window.saved.push(value)} onDeleted={()=>{}} onCancel={()=>{}}/></main></FunctionPage>
  : mode==='catalog'
  ? <PageInstanceProvider value={{id:'category-test',pageId:'products',mobile:false,args:{section:'categories'},open:()=>{}}}><CatalogPage domain="products"/></PageInstanceProvider>
  : mode==='group-detail'
  ? <PageInstanceProvider value={{id:'group-test',pageId:'products',mobile:false,args:{section:'groups'},open:()=>{}}}><CatalogPage domain="products"/></PageInstanceProvider>
  : mode==='object-reference'
  ? <PageInstanceProvider value={{id:'reference-test',pageId:'configuration',mobile:window.innerWidth<768,args:{},open:()=>{}}}><ObjectReferenceProvider><main style={{maxWidth:900,margin:'20px auto',padding:16}}><ObjectReference value={{kind:'productGroup',ref:'product-group:rates',label:'国债产品组'}}/></main></ObjectReferenceProvider></PageInstanceProvider>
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
                overflow = page.evaluate("""() => ({width:document.documentElement.scrollWidth, offenders:[...document.querySelectorAll('body *')]
                  .map(node=>({tag:node.tagName,cls:String(node.className||''),text:(node.textContent||'').slice(0,40),right:Math.round(node.getBoundingClientRect().right)}))
                  .filter(row=>row.right>innerWidth+1).slice(0,12)})""")
                assert overflow["width"] <= width + 1, overflow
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


@pytest.mark.parametrize("width", [1100, 390])
def test_category_scope_filter_and_server_paged_product_members(tmp_path, width):
    server, thread = _browser_fixture(tmp_path)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": width, "height": 800}, locale="zh-CN")
                page.set_default_timeout(7000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html?mode=catalog")
                page.locator('.ant-select:has(input[aria-label="分类归属"]) .ant-select-selector').click()
                _select_category(page, "用户")
                assert page.get_by_role("button", name="官方期货", exact=True).count() == 0
                page.get_by_role("button", name="我的期货", exact=True).click()
                page.get_by_role("heading", name="分类内产品", exact=True).wait_for()
                page.get_by_text("alice", exact=True).wait_for()
                assert page.get_by_text("未报告字段", exact=False).count() == 0
                page.get_by_text("P001", exact=True).wait_for()
                first_request = page.evaluate("window.calls.filter(call=>call.path==='/api/product-library/products').at(-1)")
                first_query = dict(parse_qsl(first_request["search"].lstrip("?")))
                assert first_query["category_id"] == "user-futures"
                assert first_query["limit"] == "25"
                assert page.get_by_text("P026", exact=True).count() == 0

                page.locator('.ant-select:has(input[aria-label="筛选数据源丛"]) .ant-select-selector').click()
                _select_category(page, "数据源丛: bundle-a")
                page.get_by_text("P002", exact=True).wait_for()
                source_request = page.evaluate("window.calls.filter(call=>call.path==='/api/product-library/products').at(-1)")
                source_query = dict(parse_qsl(source_request["search"].lstrip("?")))
                assert source_query["data_source"] == "bundle-a"

                page.get_by_role("searchbox", name="搜索分类内产品").fill("P034")
                page.wait_for_function("window.calls.some(call=>call.path==='/api/product-library/products'&&new URLSearchParams(call.search).get('query')==='P034')")
                search_request = page.evaluate("window.calls.filter(call=>call.path==='/api/product-library/products').at(-1)")
                search_query = dict(parse_qsl(search_request["search"].lstrip("?")))
                assert search_query["category_id"] == "user-futures"
                assert search_query["data_source"] == "bundle-a"
                assert search_query["query"] == "P034"
                assert not errors, errors
                overflow = page.evaluate("""() => ({width:document.documentElement.scrollWidth, offenders:[...document.querySelectorAll('body *')]
                  .map(node=>({tag:node.tagName,cls:String(node.className||''),text:(node.textContent||'').slice(0,40),right:Math.round(node.getBoundingClientRect().right)}))
                  .filter(row=>row.right>innerWidth+1).slice(0,12)})""")
                assert overflow["width"] <= width + 1, overflow
                page.screenshot(path=str(tmp_path / f"category-members-{width}.png"))
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_source_category_title_override_sends_no_bundle_owned_paths(tmp_path):
    server, thread = _browser_fixture(tmp_path)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1100, "height": 800}, locale="zh-CN")
                page.set_default_timeout(7000)
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html?mode=source-edit")
                assert page.get_by_role("button", name="添加条目", exact=True).count() == 0
                assert page.get_by_role("button", name="删除分类", exact=True).count() == 0
                page.get_by_role("textbox", name="分类名称").fill("官方期货显示名")
                page.locator(".tr-inline-actions .ant-btn-primary").click()
                page.wait_for_function("window.saved.length===1")
                update = page.evaluate("window.calls.find(call=>call.method==='PUT')")
                assert update["path"] == "/api/product-library/categories/official-futures"
                assert update["body"] == {"name": "官方期货显示名"}
                assert page.evaluate("window.saved[0].title_zh") == "官方期货显示名"
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_source_category_rename_action_is_hidden_without_manager_capability(tmp_path):
    server, thread = _browser_fixture(tmp_path)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1100, "height": 800}, locale="zh-CN")
                page.set_default_timeout(7000)
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html?mode=catalog")
                page.get_by_role("button", name="官方期货", exact=True).click()
                page.get_by_role("heading", name="分类归属", exact=True).wait_for()
                assert page.get_by_role("button", name="编辑产品分类", exact=True).count() == 0
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("width", [1100, 390])
def test_product_group_members_are_server_paged_and_bundle_scoped(tmp_path, width):
    server, thread = _browser_fixture(tmp_path)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": width, "height": 800}, locale="zh-CN")
                page.set_default_timeout(7000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html?mode=group-detail")
                page.get_by_role("button", name="国债产品组", exact=True).click()
                page.get_by_role("heading", name="组内产品", exact=True).wait_for()
                page.get_by_text("P001", exact=True).wait_for()
                assert page.get_by_text("P001", exact=True).count() == 1
                detail_request = page.evaluate("window.calls.find(call=>decodeURIComponent(call.path)==='/api/product-library/product-groups/product-group:rates')")
                assert detail_request["method"] == "GET"
                first_request = page.evaluate("window.calls.filter(call=>call.path==='/api/product-library/products').at(-1)")
                first_query = dict(parse_qsl(first_request["search"].lstrip("?")))
                assert first_query["group_ref"] == "product-group:rates"
                assert first_query["limit"] == "25"
                assert page.get_by_text("P026", exact=True).count() == 0
                assert not page.evaluate("window.calls.some(call=>decodeURIComponent(call.path).endsWith('/revisions'))")
                page.get_by_text("版本历史", exact=True).click()
                page.get_by_text("当前版本", exact=True).wait_for()
                history_request = page.evaluate("window.calls.find(call=>decodeURIComponent(call.path)==='/api/product-library/product-groups/product-group:rates/revisions')")
                history_query = dict(parse_qsl(history_request["search"].lstrip("?")))
                assert history_query == {"offset": "0", "limit": "20"}
                page.get_by_role("button", name="查看快照", exact=True).first.click()
                page.get_by_text("国债产品组快照", exact=True).wait_for()
                snapshot_request = page.evaluate("window.calls.find(call=>decodeURIComponent(call.path).endsWith('/revisions/product-group-revision:r2'))")
                assert snapshot_request["method"] == "GET"

                page.locator('.ant-select:has(input[aria-label="筛选数据源丛"]) .ant-select-selector').click()
                _select_category(page, "数据源丛: bundle-a")
                page.get_by_text("P002", exact=True).wait_for()
                source_request = page.evaluate("window.calls.filter(call=>call.path==='/api/product-library/products').at(-1)")
                source_query = dict(parse_qsl(source_request["search"].lstrip("?")))
                assert source_query["group_ref"] == "product-group:rates"
                assert source_query["data_source"] == "bundle-a"

                page.get_by_role("searchbox", name="搜索组内产品").fill("P026")
                page.wait_for_function("window.calls.some(call=>call.path==='/api/product-library/products'&&new URLSearchParams(call.search).get('query')==='P026')")
                search_request = page.evaluate("window.calls.filter(call=>call.path==='/api/product-library/products').at(-1)")
                search_query = dict(parse_qsl(search_request["search"].lstrip("?")))
                assert search_query["group_ref"] == "product-group:rates"
                assert search_query["data_source"] == "bundle-a"
                assert search_query["query"] == "P026"
                assert not errors, errors
                overflow = page.evaluate("""() => ({width:document.documentElement.scrollWidth, offenders:[...document.querySelectorAll('body *')]
                  .map(node=>({tag:node.tagName,cls:String(node.className||''),text:(node.textContent||'').slice(0,40),right:Math.round(node.getBoundingClientRect().right)}))
                  .filter(row=>row.right>innerWidth+1).slice(0,12)})""")
                assert overflow["width"] <= width + 1, overflow
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("width", [1100, 390])
def test_product_group_reference_opens_shared_detail_in_object_panel(tmp_path, width):
    server, thread = _browser_fixture(tmp_path)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": width, "height": 800}, locale="zh-CN")
                page.set_default_timeout(7000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html?mode=object-reference")
                page.locator(".tr-object-reference").click()
                page.get_by_role("heading", name="组内产品", exact=True).wait_for()
                page.get_by_text("P001", exact=True).wait_for()
                detail_call = page.evaluate(
                    "window.calls.find(call=>decodeURIComponent(call.path)==='/api/product-library/product-groups/product-group:rates')"
                )
                assert detail_call["method"] == "GET"
                products_call = page.evaluate(
                    "window.calls.find(call=>call.path==='/api/product-library/products')"
                )
                params = dict(parse_qsl(products_call["search"].lstrip("?")))
                assert params["group_ref"] == "product-group:rates"
                assert params["limit"] == "25"
                assert not errors, errors
                width_result = page.evaluate("({viewport:innerWidth,document:document.documentElement.scrollWidth})")
                assert width_result["document"] <= width_result["viewport"] + 1, width_result
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
