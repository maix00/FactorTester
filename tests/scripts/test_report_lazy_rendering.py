"""Current React report reader contracts replacing retired IIFE fixtures.

Browser plugin not available; use repository Playwright on a loopback-only
synthetic harness. No server login, real report or production access.
"""
from __future__ import annotations

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import threading

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "web/app"


@pytest.fixture(scope="module")
def reader_browser(tmp_path_factory):
    folder = tmp_path_factory.mktemp("react-report-contract")
    harness = folder / "reader.tsx"
    harness.write_text(f'''
import React from {json.dumps(str(APP / 'node_modules/react/index.js'))};
import {{createRoot}} from {json.dumps(str(APP / 'node_modules/react-dom/client.js'))};
import {{ReportBranchReader}} from {json.dumps(str(APP / 'src/components/report-branch-reader.tsx'))};
import {json.dumps(str(APP / 'src/i18n.ts'))};
import {json.dumps(str(APP / 'src/shell.css'))};
const f=(window as any).fixture;
const source={{index:async()=>{{f.calls.push('source:index');return f.index;}},chapter:async(id:string)=>{{
 f.calls.push('source:'+id);if(f.delay===id)return new Promise(resolve=>{{f.resolveDelayed=()=>resolve(f.chapters[id]);}});
 return f.chapters[id];
}}}};
window.fetch=async(input:any)=>{{const url=String(input);f.calls.push(url);
 if(url.endsWith('/index'))return new Response(JSON.stringify(f.index));
 const id=url.split('/').at(-1);if(url.includes('/chapters/')&&f.chapters[id!])return new Response(JSON.stringify(f.chapters[id!]));
 throw new Error('unexpected report request: '+url);
}};
createRoot(document.getElementById('root')!).render(<ReportBranchReader
 target={{{{publication_id:'report-one',source_kind:'publication'}}}} source={{f.local ? source : undefined}} />);
''')
    subprocess.run([str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle", "--format=iife",
                    "--target=es2022", f"--outfile={folder / 'reader.js'}"], check=True, capture_output=True)
    (folder / "index.html").write_text('<html><head><meta charset="utf-8"><link rel="stylesheet" href="reader.css"></head><body><div id="root"></div><script src="reader.js"></script></body></html>')
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(folder)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            try:
                yield browser, f"http://127.0.0.1:{server.server_port}/index.html"
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.fixture
def read_report(reader_browser):
    browser, url = reader_browser
    pages = []
    def open_reader(components, *, chapters=None, local=True, delay=None, width=1280):
        page = browser.new_page(viewport={"width": width, "height": 800})
        pages.append(page)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        contents = chapters or {"c1": {"components": components}}
        fixture = {"index": {"chapters": [{"component_id": key, "title": key} for key in contents]},
                   "chapters": contents, "local": local, "delay": delay, "calls": []}
        page.add_init_script("window.fixture=" + json.dumps(fixture))
        page.goto(url)
        page.locator(".tr-report-reading-toolbar").wait_for()
        return page, errors
    yield open_reader
    for page in pages:
        page.close()


def paragraph(text, component_id="p", parent_id=None):
    return {"component_id": component_id, "kind": "paragraph", "parent_id": parent_id, "content": text}


def choose_chapter(page, chapter):
    page.locator(".tr-report-reading-choice .ant-select").click()
    page.locator(".ant-select-item-option-content").get_by_text(chapter, exact=True).click()


def test_report_leaf_rendering_waits_for_intersection(read_report):
    # Current reader uses explicit disclosure for expensive special leaves,
    # replacing IIFE intersection mounting while preserving deferred work.
    page, errors = read_report([
        {"component_id": "section", "kind": "special", "title": "Deferred leaf"},
        paragraph("deferred body", "child", "section"),
    ])
    page.get_by_text("Deferred leaf", exact=True).wait_for()
    assert page.get_by_text("deferred body", exact=True).count() == 0
    page.get_by_text("Deferred leaf", exact=True).click()
    page.get_by_text("deferred body", exact=True).wait_for()
    assert not errors


def test_large_report_tables_render_in_idle_chunks(read_report):
    # Pagination is now the bounded-DOM mechanism, replacing idle insertion.
    for width in (1280, 390):
        page, errors = read_report([{"component_id": "table", "kind": "table", "content": {
            "columns": ["value"], "rows": [[f"row-{i}"] for i in range(2000)],
        }}], width=width)
        page.get_by_text("row-0", exact=True).wait_for()
        assert page.locator(".ant-table-tbody tr.ant-table-row").count() == 20
        assert page.get_by_text("row-1999", exact=True).count() == 0
        page.locator(".ant-pagination-item-2").click()
        page.get_by_text("row-20", exact=True).wait_for()
        assert page.locator(".ant-table-tbody tr.ant-table-row").count() == 20
        assert not errors


def test_report_chapter_cache_is_bounded_lru(read_report):
    # Only the current chapter is retained, a stricter bound than the old LRU.
    page, errors = read_report([], chapters={"c1": {"components": [paragraph("first chapter")]},
                                           "c2": {"components": [paragraph("second chapter")]}})
    page.get_by_text("first chapter", exact=True).wait_for()
    choose_chapter(page, "c2")
    page.get_by_text("second chapter", exact=True).wait_for()
    assert page.get_by_text("first chapter", exact=True).count() == 0
    assert page.evaluate("fixture.calls") == ["source:index", "source:c1", "source:c2"]
    assert not errors


def test_report_tree_index_is_data_only():
    result = subprocess.run(["node", "--test", "src/report-tree.test.ts"], cwd=APP, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr or result.stdout


def test_report_chapter_cache_is_bounded_data_only(read_report):
    page, errors = read_report([], chapters={"c1": {"components": [paragraph("old response")]},
                                           "c2": {"components": [paragraph("current response")]}}, delay="c1")
    page.wait_for_function("typeof fixture.resolveDelayed === 'function'")
    choose_chapter(page, "c2")
    page.get_by_text("current response", exact=True).wait_for()
    page.evaluate("fixture.resolveDelayed()")
    page.wait_for_timeout(50)
    assert page.get_by_text("old response", exact=True).count() == 0
    assert page.get_by_text("current response", exact=True).is_visible()
    assert not errors


def test_report_source_keeps_local_and_shared_loading_in_one_seam(read_report):
    for local in (True, False):
        page, errors = read_report([paragraph("same authorized chapter")], local=local)
        page.get_by_text("same authorized chapter", exact=True).wait_for()
        calls = page.evaluate("fixture.calls")
        assert calls == (["source:index", "source:c1"] if local else [
            "/api/public-research/report-one/index", "/api/public-research/report-one/chapters/c1"])
        assert not errors


def test_web_rich_text_preserves_nested_factor_label_brackets(read_report):
    page, errors = read_report([paragraph("[Rolling[N:5]](traderesearch://factor/factor%3Av2%3Aexample)")])
    button = page.locator("button[data-tr-report-link]")
    button.wait_for()
    assert button.inner_text() == "Rolling[N:5]"
    assert not errors


def test_report_job_links_keep_the_federated_server_route():
    result = subprocess.run(["node", "--test", "--test-name-pattern=report Job", "src/report-tree.test.ts"],
                            cwd=APP, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr or result.stdout
