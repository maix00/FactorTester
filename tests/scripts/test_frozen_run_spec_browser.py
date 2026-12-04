"""The React Job page must show the complete, owner-scoped frozen RunSpec."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import subprocess
import threading

from playwright.sync_api import sync_playwright
from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "web/app"


def test_job_approval_preserves_execution_node_routing_and_refreshes_status(tmp_path):
    harness = tmp_path / "approval.tsx"
    bundle = tmp_path / "approval.js"
    harness.write_text(
        f"""
import React from {json.dumps(str(APP / 'node_modules/react/index.js'))};
import {{createRoot}} from {json.dumps(str(APP / 'node_modules/react-dom/client.js'))};
import {{JobDetail}} from {json.dumps(str(APP / 'src/components/job-detail.tsx'))};
import {{AuthGate}} from {json.dumps(str(APP / 'src/auth.tsx'))};
import {{PageInstanceProvider}} from {json.dumps(str(APP / 'src/page-instance.ts'))};
import {json.dumps(str(APP / 'src/i18n.ts'))};
createRoot(document.getElementById('root')!).render(<AuthGate><PageInstanceProvider
  value={{{{id: "test", pageId: "job-detail", args: {{}}, mobile: false,
    open: (page, args) => {{ window.opened = {{page, args}}; }}}}}}>
  <JobDetail job={{{{ job_id: "job-1", server_id: "peer-manager", execution_node_id: "runner-1" }}}}
    readOnly={{new URLSearchParams(location.search).has("read-only")}} />
</PageInstanceProvider></AuthGate>);
""", encoding="utf-8",
    )
    subprocess.run(
        [str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle", "--format=iife",
         "--target=es2020", f"--outfile={bundle}"],
        cwd=APP, check=True, capture_output=True, text=True,
    )
    (tmp_path / "index.html").write_text(
        '<title>Job approval</title><meta name="viewport" content="width=device-width"><div id="root"></div>',
        encoding="utf-8",
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                for width, read_only, remote in ((1100, False, False), (390, True, False), (390, False, True)):
                    page = browser.new_page(viewport={"width": width, "height": 800})
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    suffix = "?read-only" if read_only else "?remote" if remote else ""
                    page.goto(f"http://127.0.0.1:{server.server_port}/index.html{suffix}")
                    page.evaluate("""() => {
                      localStorage.setItem('tr.language', 'zh');
                      window.EventSource = class { addEventListener() {} close() {} };
                      window.approvals = [];
                      window.restores = [];
                      window.fetch = async (input, init) => {
                        const path = String(input);
                        let status = 200, data;
                        if (path === '/api/session') {
                          data = {session: {username: 'alice'}};
                        } else if (path === '/api/public/entry') {
                          data = {};
                        } else if (path === '/api/server/network-info') {
                          data = {server_id: location.search.includes('remote') ? 'local-manager' : 'peer-manager'};
                        } else if (path.endsWith('/restore')) {
                          window.restores.push([path, init.method]);
                          data = {workspace: {workspace_id: 'restored-workspace'}, execution_selection_restored: false};
                        } else if (path.includes('/approve?')) {
                          window.approvals.push([path, init.method]);
                          if (window.approvals.length === 1) {
                            status = 409;
                            data = {success: false, error: '请重试批准'};
                          } else {
                            data = {success: true, status: 'queued'};
                          }
                        } else {
                          data = {
                            execution_plan: {kind: 'nautilus_strategy_family', execution_mode: 'process'},
                            job_spec: {execution_binding: {target: {node_id: 'runner-1'}}},
                            task_detail: {job: {job_id: 'job-1', owner: 'alice', status: window.approvals.length === 2
                              ? 'queued' : 'awaiting_confirmation',
                              plan_notices: [{severity: 'confirmation_required', message: '请核对冻结配置'}]}},
                          };
                        }
                        return new Response(JSON.stringify(data), {
                          status, headers: {'Content-Type': 'application/json'},
                        });
                      };
                    }""")
                    page.add_script_tag(path=str(bundle))
                    assert page.title() == "Job approval"
                    expect(page.get_by_text("请核对冻结配置")).to_be_visible()
                    approval = page.get_by_role("button", name="批准运行")
                    if read_only:
                        expect(approval).to_have_count(0)
                    else:
                        expect(approval).to_be_visible()
                        approval.click()
                        expect(page.get_by_text("请重试批准")).to_be_visible()
                        approval.click()
                        expect(page.get_by_text("排队中").first).to_be_visible()
                        expect(approval).to_have_count(0)
                        assert page.evaluate("window.approvals") == [
                            ["/api/jobs/job-1/approve?server_id=peer-manager&node_execution=1", "POST"],
                        ] * 2
                    page.get_by_role("tab", name="运行配置", exact=True).click()
                    expect(page.get_by_text("nautilus_strategy_family", exact=True)).to_have_count(0)
                    page.get_by_role("button", name="冻结执行计划").click()
                    expect(page.get_by_text("nautilus_strategy_family", exact=True)).to_be_visible()
                    page.get_by_role("button", name="冻结执行绑定").click()
                    expect(page.get_by_text("runner-1", exact=True)).to_be_visible()
                    restore = page.get_by_role("button", name="用历史配置新建")
                    if read_only or remote:
                        expect(restore).to_have_count(0)
                        assert page.evaluate("window.restores") == []
                    else:
                        restore.click()
                        page.wait_for_function("!!window.opened")
                        assert page.evaluate("window.restores") == [
                            ["/api/test-authoring/jobs/job-1/restore", "POST"],
                        ]
                        assert page.evaluate("window.opened") == {
                            "page": "test-bench",
                            "args": {"workspaceId": "restored-workspace", "testTab": "configuration"},
                        }
                    assert errors == []
                    page.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def test_frozen_run_spec_displays_configuration_and_clickable_references(tmp_path):
    harness = tmp_path / "harness.tsx"
    bundle = tmp_path / "harness.js"
    harness.write_text(
        f"""
import React from {json.dumps(str(APP / 'node_modules/react/index.js'))};
import {{createRoot}} from {json.dumps(str(APP / 'node_modules/react-dom/client.js'))};
import {{FrozenRunSpec}} from {json.dumps(str(APP / 'src/components/frozen-run-spec.tsx'))};
import {{ObjectReferenceContext}} from {json.dumps(str(APP / 'src/components/object-reference.tsx'))};
import {json.dumps(str(APP / 'src/i18n.ts'))};
createRoot(document.getElementById('root')!).render(
  <ObjectReferenceContext.Provider value={{value => {{ (window as any).opened = value; }}}}>
    <FrozenRunSpec hash={{'a'.repeat(64)}} serverID="remote" />
  </ObjectReferenceContext.Provider>);
""", encoding="utf-8",
    )
    subprocess.run(
        [str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle", "--format=iife",
         "--target=es2020", f"--outfile={bundle}"],
        cwd=APP, check=True, capture_output=True, text=True,
    )
    (tmp_path / "index.html").write_text('<div id="root"></div>', encoding="utf-8")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1100, "height": 800})
                page.set_default_timeout(5000)
                page.goto(f"http://127.0.0.1:{server.server_port}/index.html")
                page.evaluate("""() => {
                  localStorage.setItem('tr.language', 'zh');
                  window.fetch = async input => {
                    window.requested = String(input);
                    return new Response(JSON.stringify({success: true, run_spec: {
                      run_spec_hash: 'a'.repeat(64), run_spec_version: 2, configuration_id: 'configuration-7',
                      complete_parameters_json: '{}', run_spec: {
                        workspace_id: 'workspace-7', retention_mode: 'all',
                        configuration: {shared: {factor_ref: 'factor:v2:fixture', product_ref: 'T.CFE'},
                          execution: {backend: 'legacy', fee: 3},
                          deep: {level1: {level2: {level3: {level4: {level5: {level6: {level7: {
                            factor_ref: 'factor:v2:deep'
                          }}}}}}}}},
                      },
                    }}), {status: 200, headers: {'Content-Type': 'application/json'}});
                  };
                }""")
                page.add_script_tag(path=str(bundle))
                page.get_by_text("configuration-7", exact=True).wait_for()
                assert "server_id=remote" in page.evaluate("requested")
                assert page.get_by_text("workspace-7", exact=True).is_visible()
                assert page.get_by_text("legacy", exact=True).is_visible()
                page.get_by_role("button", name="查看 factor:v2:fixture 的信息").click()
                assert page.evaluate("opened.kind") == "factor"
                assert page.evaluate("opened.ref") == "factor:v2:fixture"
                assert page.get_by_role("button", name="查看 T.CFE 的信息").is_visible()
                for label in ["deep", "level1", "level2", "level3", "level4", "level5", "level6", "level7"]:
                    page.get_by_text(label, exact=True).click()
                page.get_by_role("button", name="查看 factor:v2:deep 的信息").click()
                assert page.evaluate("opened.ref") == "factor:v2:deep"
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
