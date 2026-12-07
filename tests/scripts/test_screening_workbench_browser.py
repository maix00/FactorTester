"""Actual test workbench: registered snapshot type -> edit -> resolve -> save -> Run.

Loopback API responses are explicit frontend fixtures, not OAuth/AMQP proof.
The source/worker/persistence contracts are independently tested with real code.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import subprocess
import threading

from playwright.sync_api import sync_playwright, expect
from server.services.configuration_authoring.native_venues import backtest_editor_contract
from server.services.screening_strategy_templates import screening_catalog

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "web/app"


def test_registered_snapshot_job_runs_from_the_real_workbench_without_bar_selection(tmp_path):
    template = screening_catalog()["items"][0]
    params = {field["key"]: field["default"] for field in template["configuration_schema"]["fields"] if "default" in field}
    params.update(source_snapshot_ref="fund-product:48bcd86f688871c3e742", decision_at="2026-12-04T12:30:00+08:00")
    config = {"schema_version": 3, "shared": {"factors": []}, "ui": {}, "analyses": {"screening": {"strategy_bindings": [{
        "binding_id": "binding:screening", "strategy_id": "screening:test", "template_ref": template["template_ref"],
        "revision_ref": template["revision_ref"], "parameters": params,
    }]}}}
    fixture = {"contract": backtest_editor_contract(locale="zh"), "catalog": screening_catalog(), "configuration": config}
    fixture["contract"]["outputs"] = []
    (tmp_path / "fixture.json").write_text(json.dumps(fixture, ensure_ascii=False))
    harness = tmp_path / "workbench.tsx"
    harness.write_text(f'''
import React from {json.dumps(str(APP / 'node_modules/react/index.js'))};
import {{createRoot}} from {json.dumps(str(APP / 'node_modules/react-dom/client.js'))};
import {{TestConfigurationPage}} from {json.dumps(str(APP / 'src/pages/test-configuration.tsx'))};
import {{PageInstanceProvider}} from {json.dumps(str(APP / 'src/page-instance.ts'))};
import {{AppTheme}} from {json.dumps(str(APP / 'src/components/app-theme.tsx'))};
import {json.dumps(str(APP / 'src/i18n.ts'))};
import {json.dumps(str(ROOT / 'static/vendor/web-app/base.css'))};
import {json.dumps(str(APP / 'src/shell.css'))};
const nativeFetch=window.fetch;const f=await nativeFetch('/fixture.json').then(r=>r.json());
f.calls=[];f.runs=[];f.revision=1;
const target={{manager_id:'fixture-manager',node_id:'snapshot-node',service_id:'worker',test_types:['screening']}};
f.plan={{plan_version:2,run_spec:{{analyses:['screening'],output_requests:[],retention_mode:'full',configuration:f.configuration}},execution:{{mode:'auto',manager_id:'fixture-manager',bundles:[]}}}};
window.fixture=f;
window.EventSource=class{{addEventListener(){{}}close(){{}}}};
window.fetch=async(input,options={{}})=>{{const url=String(input),body=options.body?JSON.parse(String(options.body)):null;f.calls.push({{url,method:options.method||'GET',body}});
 const respond=value=>Promise.resolve(new Response(JSON.stringify(value),{{status:200,headers:{{'Content-Type':'application/json'}}}}));
 if(url.includes('/configuration-schema'))return respond(f.contract);
 if(url==='/api/strategy-library/factor-strategies')return respond(f.catalog);
 if(url.startsWith('/api/strategy-library/factor-strategies/'))return respond({{template:f.catalog.items[0]}});
 if(url==='/api/server/network-info')return respond({{server:{{server_id:'fixture-manager'}},servers:[]}});
 if(url.startsWith('/api/test-authoring/execution-targets'))return respond({{targets:[{{route_id:'node-route',online:true,target,offers:[],runtime_adapters:{{}}}}]}});
 if(url==='/api/test-authoring/execution-plan/resolve'){{
   if(body.execution_plan.execution.bundles.length)throw Error('unexpected Bar Bundle selection');
   return respond({{binding:{{target,route_id:'node-route',service_port:8000,test_type:'screening',input_mode:'retained-snapshot.v1',snapshot_identity:{{owner:'fixture-owner'}},inputs:[]}},binding_ref:'a'.repeat(64)}});
 }}
 if(url==='/api/test-authoring/workspaces/ws/configuration'){{
   if(options.method==='PUT'){{if(body.expected_revision!==f.revision)throw Error('stale save');f.plan=body.execution_plan;f.revision++;}}
   return respond({{configuration:{{payload:f.plan.run_spec.configuration,execution_plan:f.plan,revision:f.revision}}}});
 }}
 if(url==='/api/runs?server_id=fixture-manager'){{f.runs.push(body);return respond({{jobs:[{{job_id:'screening-job',kind:'screening',status:'submitted',service_port:8000}}],resolved:{{manager_id:'fixture-manager'}}}});}}
 if(url.startsWith('/api/jobs/history?'))return respond({{success:true,workspace_id:'ws',storage_server_id:'fixture-manager',jobs:[],has_more:false}});
 if(url==='/api/test-authoring/workspaces')return respond({{workspaces:[{{workspace_id:'ws',title:'筛选配置'}}]}});
 throw Error('unexpected interface '+url);
}};
createRoot(document.getElementById('root')!).render(<AppTheme><PageInstanceProvider value={{{{id:'snapshot-page',pageId:'test-configuration',args:{{workspaceId:'ws'}},mobile:false,active:true,open:()=>{{}}}}}}><TestConfigurationPage/></PageInstanceProvider></AppTheme>);
''', encoding="utf-8")
    # ESM allows this fixture's initial JSON read; production entries retain their existing format.
    subprocess.run([str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle", "--minify", "--format=esm",
                    "--target=es2022", f"--outfile={tmp_path / 'workbench.js'}"], cwd=APP,
                   check=True, capture_output=True, text=True)
    (tmp_path / "index.html").write_text('<title>TradeResearch 筛选测试台</title><link rel="icon" href="data:,"><link rel="stylesheet" href="workbench.css"><div id="root"></div><script type="module" src="workbench.js"></script>')
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
                page.set_default_timeout(10000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda message: errors.append(message.text) if message.type in {"warning", "error"} else None)
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
                page.wait_for_function("fixture.calls.some(c=>c.url==='/api/test-authoring/execution-plan/resolve')")
                assert not page.get_by_text("请选择来源和有效的输入区间", exact=True).count()
                page.get_by_role("tab", name="配置", exact=True).click()
                (tmp_path / "workbench-before-edit.txt").write_text(page.locator("body").inner_text())
                page.get_by_role("complementary").locator(".tr-config-nav-list button").filter(has_text="screening:test").click()
                field = page.get_by_label("分组研究容量比例（非实盘配置）")
                field.wait_for()
                field.fill("0.25")
                field.blur()
                previous = page.get_by_label("上期筛选任务", exact=True)
                previous.fill("owned-previous-job")
                previous.blur()
                save = page.get_by_role("button", name="保存", exact=True)
                save.wait_for()
                expect(save).to_be_enabled()
                save.click()
                page.wait_for_function("fixture.revision === 2")
                assert page.evaluate("fixture.plan.run_spec.configuration.analyses.screening.strategy_bindings[0].parameters.capacity__fraction") == 0.25
                assert page.evaluate("fixture.plan.run_spec.configuration.analyses.screening.previous_job_id") == "owned-previous-job"
                assert page.evaluate("fixture.plan.execution.bundles") == []
                assert page.get_by_label("产品范围", exact=True).count() == 0
                page.screenshot(path=str(tmp_path / "screening-workbench-desktop.png"))
                page.set_viewport_size({"width":390,"height":844})
                field.wait_for()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.screenshot(path=str(tmp_path / "screening-workbench-mobile.png"))
                page.set_viewport_size({"width":1440,"height":1000})
                run = page.get_by_role("button", name="运行", exact=True)
                expect(run).to_be_enabled()
                run.click()
                page.wait_for_function("fixture.runs.length === 1")
                request = page.evaluate("fixture.runs[0]")
                assert request["analyses"] == ["screening"]
                assert request["configuration_revision"] == 2
                assert "execution_selection" not in request
                assert page.evaluate("fixture.plan.execution.bundles") == []
                assert request["expected_execution_binding_ref"] == "a" * 64
                assert not errors
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
