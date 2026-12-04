"""Web account management against a device bridge fixture."""
import json
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[2] / "web/app"


@pytest.mark.parametrize("width", [1120, 390])
def test_trading_selects_and_checks_accounts_on_the_current_device(tmp_path, width):
    imports = {
        "REACT_MODULE": APP / "node_modules/react/index.js",
        "DOM_MODULE": APP / "node_modules/react-dom/client.js",
        "AUTH_MODULE": APP / "src/auth.tsx",
        "TRADING_MODULE": APP / "src/pages/trading.tsx",
        "PAGE_INSTANCE_MODULE": APP / "src/page-instance.ts",
        "SHELL_CSS": APP / "src/shell.css",
        "I18N_MODULE": APP / "src/i18n.ts",
    }
    source = """
import React from REACT_MODULE;
import {createRoot} from DOM_MODULE;
import {AuthGate} from AUTH_MODULE;
import {TradingPage} from TRADING_MODULE;
import {PageInstanceProvider} from PAGE_INSTANCE_MODULE;
import SHELL_CSS;
import I18N_MODULE;
window.fetch = async input => new Response(JSON.stringify(
  new URL(String(input),location.origin).pathname === '/api/session'
    ? {session:{username:'fixture',role:'user'}} : {}
));
const accounts = [
  {id:'demo.paper',mode:'paper',accountMask:'P••01',attached:false},
  {id:'demo.live',mode:'live',accountMask:'L••02',attached:false},
].map(account => ({...account,connection:'not_checked',quotePermissions:[]}));
window.trCalls = [];
window.tradeResearchClient = {dataSources:{async request(message){
  window.trCalls.push(message);
  if(message.action === 'capabilities') return {schema_version:1,install_connector:true};
  if(message.action === 'attach') accounts.forEach(account => {
    if(message.account_ids.includes(account.id)) account.attached = true;
  });
  if(message.action === 'probe') {
    accounts.find(account => account.id === message.account_id).connection = 'reachable';
  }
  if(message.action === 'account_snapshot') return {orders_sample:2,positions:1};
  if(message.action === 'paper_submit') {
    return {request_id:message.request_id,status:'submitted',filled_quantity:'0'};
  }
  return {connections:[{id:'demo',provider:'demo',name:'User connector',accounts}],
    runtime_available:true,import_modes:[],deviceID:'fixture-device',
    presets:[{id:'demo',name:'User connector',operations:['account_snapshot','paper_submit','paper_order','paper_cancel']}]};
}}};
createRoot(document.getElementById('root')).render(
  <PageInstanceProvider value={{id:'trading',pageId:'trading',mobile:innerWidth<600,args:{},open:()=>{}}}>
    <AuthGate><TradingPage/></AuthGate>
  </PageInstanceProvider>
);
"""
    for marker, path in imports.items():
        source = source.replace(marker, json.dumps(str(path)))
    harness = tmp_path / "harness.tsx"
    harness.write_text(source)
    bundle = tmp_path / "harness.js"
    subprocess.run(
        [str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle",
         "--format=iife", f"--outfile={bundle}"],
        check=True, cwd=APP, capture_output=True,
    )
    (tmp_path / "index.html").write_text(
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<link rel="stylesheet" href="/harness.css"><div id="root"></div>',
    )
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        partial(SimpleHTTPRequestHandler, directory=str(tmp_path)),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(locale="en-US", viewport={"width": width, "height": 820})
                page.set_default_timeout(8000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
                page.evaluate("history.replaceState(null, '', '/app')")
                page.add_script_tag(path=str(bundle))
                page.get_by_role("button", name="Data sources", exact=True).click()
                settings = page.get_by_role("dialog", name="Data sources")
                settings.get_by_role("button", name="Install connector").click()
                assert page.evaluate("trCalls.find(m => m.action === 'install_connector')") == {
                    "action": "install_connector",
                }
                settings.get_by_role("button", name="Close").click()
                page.get_by_role("button", name="Add account").click()
                picker = page.get_by_role("dialog", name="Select accounts")
                picker.get_by_text("P••01").wait_for()
                assert picker.get_by_text("L••02").count() == 0
                if width == 390:
                    picker.get_by_text("P••01").click()
                    assert picker.get_by_role("checkbox", name="P••01").is_checked()
                else:
                    picker.get_by_role("row").filter(has_text="P••01").get_by_role("checkbox").check()
                picker.get_by_role("button", name="Add account").click()
                page.get_by_role("button", name="Check connection").click()
                page.get_by_text("Connected", exact=True).wait_for()
                account = page.get_by_role("button", name="Check connection")
                if width == 390:
                    assert account.evaluate("node => node.getBoundingClientRect().right <= innerWidth")
                    assert page.locator(".tr-broker-account-list li").count() == 1
                    assert page.locator(".tr-broker-accounts .ant-card-head-title").evaluate_all(
                        "nodes => nodes.length >= 2 && nodes.every(node => node.scrollWidth <= node.clientWidth)",
                    )
                page.screenshot(path=str(tmp_path / f"trading-{width}.png"), animations="disabled")
                page.get_by_role("button", name="Actions", exact=True).click()
                page.get_by_role("menuitem", name="Read broker account").click()
                page.get_by_text("2 recent orders · 1 positions").wait_for()
                page.get_by_role("button", name="Paper limit order").click()
                order = page.get_by_role("dialog", name="Paper limit order")
                order.get_by_role("textbox", name="Symbol").fill("rb-2601.SHF")
                order.get_by_role("textbox", name="Limit price").fill("3256.12500")
                order.get_by_role("spinbutton", name="Quantity").fill("250")
                order.get_by_role("button", name="Submit paper order").click()
                page.get_by_text("Submitted", exact=True).wait_for()
                submitted = page.evaluate("trCalls.find(m => m.action === 'paper_submit')")
                assert submitted["account_id"] == "demo.paper"
                assert submitted["instrument"] == "rb-2601.SHF"
                assert submitted["quantity"] == 250
                assert submitted["limit_price"] == "3256.12500"
                page.get_by_role("tab", name="Live trading", exact=True).click()
                assert page.get_by_role("button", name="Paper limit order").count() == 0
                page.get_by_role("button", name="Add account").click()
                picker.get_by_text("L••02").wait_for()
                assert picker.get_by_text("P••01").count() == 0
                mutations = page.evaluate("trCalls.filter(m => ['attach','probe'].includes(m.action))")
                assert mutations == [
                    {"action": "attach", "account_ids": ["demo.paper"]},
                    {"action": "probe", "account_id": "demo.paper"},
                ]
                assert page.url.endswith("/app")
                assert not errors, errors
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
