"""Exercise React's native backtest results through the existing Job APIs."""

import json
import shutil
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "web/app"


@pytest.mark.parametrize("ledger_only", [False, True], ids=["full-results", "positions-only"])
def test_native_results_render_and_download_retained_gzip_ledger(tmp_path, ledger_only):
    harness = tmp_path / "results.tsx"
    bundle = tmp_path / "results.js"
    harness.write_text(f"""
import React from {json.dumps(str(APP / 'node_modules/react/index.js'))};
import {{createRoot}} from {json.dumps(str(APP / 'node_modules/react-dom/client.js'))};
import {{JobDetail}} from {json.dumps(str(APP / 'src/components/job-detail.tsx'))};
import {{PageInstanceProvider}} from {json.dumps(str(APP / 'src/page-instance.ts'))};
import {json.dumps(str(APP / 'src/i18n.ts'))};
import {json.dumps(str(APP / 'src/shell.css'))};
createRoot(document.getElementById("root")!).render(
  <PageInstanceProvider value={{{{ id:"job", pageId:"job-detail", args:{{}}, mobile:innerWidth<600, open:()=>{{}} }}}}>
    <JobDetail job={{{{ job_id:"replay", server_id:"peer", execution_node_id:"execution" }}}} />
  </PageInstanceProvider>
);
""", encoding="utf-8")
    subprocess.run(
        [str(APP / "node_modules/.bin/esbuild"), str(harness), "--bundle", "--format=iife",
         "--minify", f"--outfile={bundle}"],
        check=True, capture_output=True,
    )
    (tmp_path / "app").write_text(
        '<title>Native Job results</title><meta name="viewport" content="width=device-width"><link rel="icon" href="data:,"><link rel="stylesheet" href="/results.css">'
        '<div id="root"></div><script src="/results.js"></script>', encoding="utf-8",
    )

    relative_assets = Path("vendor/lightweight-charts/lightweight-charts.standalone.production.js")
    asset = tmp_path / "app-static" / relative_assets
    asset.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "static" / relative_assets, asset)

    class Handler(SimpleHTTPRequestHandler):
        extensions_map = {**SimpleHTTPRequestHandler.extensions_map, "": "text/html"}

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(tmp_path)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}/app"
    reports = {
        "engine": "nautilus_trader",
        "evaluation_split_date": "2024-01-02",
        "return_segments": {
            "full": {"observations": 2, "statistics": {"Max Drawdown": -0.02}},
            "in_sample": {"observations": 1, "statistics": {}},
            "out_of_sample": {"observations": 1, "statistics": {}},
        },
        "turnover": {"accounts": [
            {"account_id": "CFFEX-001", "fill_days": 3, "observations": 2, "average": 0.12},
        ]},
    }
    result = {"engine": "nautilus_trader"} if ledger_only else {"reports": reports}
    file = "positions.csv.gz" if ledger_only else "fills.csv.gz"
    file_label = "持仓" if ledger_only else "成交"
    files = (file,) if ledger_only else (
        "tearsheet.html", file, "nautilus_receipt.json", "portfolio_equity.json",
    )
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=True)
            try:
                for width in (1120, 390):
                    page = browser.new_page(viewport={"width": width, "height": 820})
                    errors = []
                    issued = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                    page.add_init_script("localStorage.setItem('tr.language', 'zh')")
                    page.route("**/api/jobs/replay?*", lambda route: route.fulfill(json={
                        "job_id": "replay", "kind": "backtest", "status": "succeeded",
                    }))
                    page.route("**/api/jobs/replay/result?*", lambda route: route.fulfill(
                        json={"result": result},
                    ))
                    page.route("**/api/jobs/replay/artifacts?*", lambda route: route.fulfill(
                        json={"artifacts": [{"name": name} for name in files]},
                    ))
                    metrics = []
                    def equity(route):
                        metrics.append(route.request.post_data_json["sample_by"])
                        route.fulfill(json={"data": {"series": [{
                            "label": "CFFEX-001", "currency": "CNY",
                            "timestamps": ["2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z"],
                            "values": [100, 98], "drawdown": [0, -0.02], "max_drawdown": [0, -0.02],
                        }]}})
                    page.route("**/api/jobs/replay/artifacts/portfolio_equity.json/query?*", equity)

                    def grant(route):
                        issued.append(route.request.url)
                        route.fulfill(json={"access": {
                            "url": f"{url.rsplit('/', 1)[0]}/download", "bearer": "test-token",
                        }})
                    page.route("**/api/jobs/replay/artifacts/*/access?*", grant)
                    page.route("**/download", lambda route: route.fulfill(
                        body=b"compressed ledger sample", content_type="application/gzip",
                    ))
                    page.goto(url)
                    assert page.title() == "Native Job results"
                    page.get_by_role("tab", name="结果", exact=True).click()
                    assert issued == []
                    assert metrics == []
                    if ledger_only:
                        expect(page.get_by_role("heading", name="结果文件")).to_be_visible()
                    else:
                        expect(page.get_by_text("样本内截至 2024-01-02（UTC）")).to_be_visible()
                        expect(page.get_by_role("cell", name="-2%")).to_be_visible()
                        expect(page.get_by_role("cell", name="12%")).to_be_visible()
                        page.get_by_role("tab", name="净值与回撤").click()
                        equity_chart = page.get_by_role("img", name="净值 · CFFEX-001", exact=True)
                        expect(equity_chart.locator("canvas").first).to_be_visible()
                        page.get_by_text("回撤", exact=True).click()
                        expect(page.get_by_label("回撤 · CFFEX-001", exact=True)).to_be_visible()
                        assert metrics == ["values", "drawdown"]
                        page.get_by_role("tab", name="结果文件").click()
                    expect(page.get_by_text(file, exact=True)).to_be_visible()
                    page.screenshot(path=str(tmp_path / f"native-results-{width}.png"), animations="disabled")
                    with page.expect_download() as download:
                        page.get_by_role("button", name=f"下载 {file_label}", exact=True).click()
                    assert download.value.suggested_filename == file
                    assert download.value.path().read_bytes() == b"compressed ledger sample"
                    assert issued == [f"{url.rsplit('/', 1)[0]}/api/jobs/replay/artifacts/{file}/access?server_id=peer&node_execution=1"]
                    assert errors == []
                    assert page.url == url
                    page.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
