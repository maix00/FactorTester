"""Isolated actual editor/ResultView QA over a persisted private Job result.

Browser plugin not available: existing Playwright/Chrome fallback. No Manager,
paid source, scheduler, authentication session or production service is started.
"""

import argparse
import json
from pathlib import Path
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs, unquote
from playwright.sync_api import sync_playwright
from server.services.screening_strategy_templates import screening_catalog, screening_template


def verify(result_path, output):
    root = Path(__file__).resolve().parents[2]
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    result = json.loads(result_path.read_text())
    catalog = screening_catalog()
    template = catalog["items"][0]
    binding = dict(
        binding_id="binding:screening",
        strategy_id=result["strategy_id"],
        template_ref=template["template_ref"],
        revision_ref=result["strategy_revision"],
        parameters=result["parameters"],
    )
    fixture = dict(
        catalog=catalog,
        result=result,
        configuration=dict(
            schema_version=3,
            shared={"factors": []},
            ui={},
            analyses={"screening": {"strategy_bindings": [binding]}},
        ),
    )
    subprocess.run(
        [
            str(root / "web/app/node_modules/.bin/esbuild"),
            str(root / "tests/fixtures/screening_editor.tsx"),
            "--bundle",
            "--format=iife",
            "--target=es2020",
            "--loader:.ttf=dataurl",
            "--outfile=" + str(output / "harness.js"),
        ],
        check=True,
        cwd=root,
        env=__import__("os").environ
        | {"NODE_PATH": str(root / "web/app/node_modules")},
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            parsed = urlsplit(self.path)
            if parsed.path.startswith("/api/strategy-library/factor-strategies/"):
                template = screening_template(unquote(parsed.path.rsplit("/", 1)[1]), parse_qs(parsed.query).get("revision_ref", [None])[0])
                if template is None:
                    self.send_response(404); self.end_headers(); return
                body = json.dumps({"success": True, "template": template}).encode()
                kind = "application/json"
            elif self.path == "/api/strategy-library/factor-strategies":
                body = json.dumps(catalog).encode()
                kind = "application/json"
            elif self.path in ["/harness.js", "/harness.css"]:
                body = (output / self.path[1:]).read_bytes()
                kind = (
                    "application/javascript"
                    if self.path.endswith(".js")
                    else "text/css"
                )
            elif self.path == "/":
                body = (
                    '<html lang="zh-CN"><meta charset="utf-8"><title>TradeResearch 筛选配置</title><link rel="icon" href="data:,"><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/harness.css"><div id="root"></div><script>window.fixture='
                    + json.dumps(fixture, ensure_ascii=False).replace("<", "\\u003c")
                    + ';</script><script src="/harness.js"></script></html>'
                ).encode()
                kind = "text/html"
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", kind + ";charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

    http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                channel="chrome",
            )
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
                page.set_default_timeout(15000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda message: errors.append(message.text) if message.type in {"warning", "error"} else None)
                response = page.goto("http://127.0.0.1:" + str(http.server_port))
                assert response.status == 200
                assert page.title() == "TradeResearch 筛选配置"
                field = page.get_by_label("分组研究容量比例（非实盘配置）")
                try:
                    field.wait_for()
                except Exception:
                    page.screenshot(path=str(output / "failure.png"))
                    (output / "failure-visible.txt").write_text(page.locator("body").inner_text())
                    (output / "failure-errors.json").write_text(json.dumps(errors))
                    raise
                assert page.locator("#valid").inner_text() == "true"
                field.fill("0.25")
                field.blur()
                page.wait_for_timeout(300)
                edited = json.loads(page.evaluate("window.editorDraft"))
                assert (
                    edited["analyses"]["screening"]["strategy_bindings"][0][
                        "parameters"
                    ]["capacity__fraction"]
                    == 0.25
                )
                assert (
                    edited["shared"]["factors"] == []
                    and page.locator("#valid").inner_text() == "true"
                )
                (output / "edited_configuration.json").write_text(
                    json.dumps(edited, ensure_ascii=False)
                )
                page.locator("#result").get_by_text("members", exact=True).click()
                page.wait_for_timeout(250)
                assert page.locator("#result .ant-table-row").count() == 20
                page.locator("#result .ant-pagination-next").click()
                page.wait_for_timeout(250)
                assert page.locator("#result .ant-table-row").count() == 20
                page.locator("#result").screenshot(path=str(output / "job-members.png"))
                page.evaluate("scrollTo(0,0)")
                page.screenshot(path=str(output / "desktop.png"))
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("scrollTo(0,0)")
                page.screenshot(path=str(output / "mobile.png"))
                assert (
                    page.get_by_label("来源冻结快照引用").input_value()
                    == result["source_snapshot_ref"]
                )
                assert not errors, errors
                receipt = dict(
                    status="passed-isolated-components",
                    actual_editor=True,
                    actual_result_view=True,
                    persisted_job_members=len(result["members"]),
                    component_fieldsets=page.locator("fieldset").count(),
                    viewports=[[1440, 1000], [390, 844]],
                    page_errors=errors,
                    financial_requests=0,
                    production_modified=False,
                )
                (output / "qa.json").write_text(json.dumps(receipt, indent=2))
                return receipt
            finally:
                browser.close()
    finally:
        http.shutdown()
        http.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.result, args.output)))
