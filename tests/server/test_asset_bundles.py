"""React-only asset delivery after retirement of the legacy page shell."""

from __future__ import annotations

import gzip
import json
from io import BytesIO
from urllib.parse import urlparse

import pytest

from server.manager import web_assets as assets
from server.manager.http.core_get_routes import CoreGetRoutesMixin
from server.manager.web_assets import web_app_static_file


class _Handler:
    def __init__(self, accept_encoding="gzip"):
        self.headers = {"Accept-Encoding": accept_encoding}
        self.sent: list[tuple] = []
        self.status = None
        self.wfile = BytesIO()

    def _session(self):
        return None

    def _get_manager_identity_route(self, _parsed):
        return False

    def _public_login_gate(self, _parsed, *, method="GET"):
        return True

    def _redirect_configured_ingress(self, _parsed, *, next_path="/"):
        return False

    def _reject_retired_local_identity_route(self, _parsed):
        return False

    def send_response(self, status):
        self.status = status

    def send_header(self, *args):
        self.sent.append(args)

    def end_headers(self):
        pass

    def header(self, name):
        return dict(self.sent).get(name)

    def send_error(self, status, *args, **kwargs):
        self.status = status

    def __getattr__(self, name):
        if name.startswith(("_get_", "_serve_")) or name.endswith("_get"):
            return lambda *args, **kwargs: False
        raise AttributeError(name)


def test_react_shell_and_artifact_frame_use_versioned_app_assets():
    versions = assets.web_app_asset_versions()
    body = assets.web_app_shell_bytes().decode()
    assert "/app-static/vendor/web-app/loader.js?v=" + versions[
        "vendor/web-app/loader.js"
    ] in body
    assert "/app-static/base.css?v=" + versions["base.css"] in body
    marker = 'data-tr-asset-versions="'
    encoded = body.split(marker, 1)[1].split('"', 1)[0]
    import html

    assert json.loads(html.unescape(encoded)) == versions
    assert "data-tr-legacy-revision" not in body
    assert f'artifact-frame.js?v={versions["vendor/web-app/artifact-frame.js"]}' in (
        assets.web_app_frame_bytes().decode()
    )


def test_only_react_and_explicit_agent_integration_assets_are_readable():
    for relative in (
        "vendor/web-app/loader.js",
        "vendor/web-app/desktop.js",
        "base.css",
        "vendor/web-app/agent/chatkit/mount.js",
        "vendor/web-app/agent/chatkit/runtime-controls.js",
        "vendor/web-app/agent/chatkit/adapter.js",
        "vendor/web-app/agent/chatkit/conversations.js",
        "vendor/web-app/agent/chatkit/event-source.js",
        "vendor/web-app/agent/chatkit/protocol.js",
        "vendor/web-app/agent/chatkit/stream.js",
        "vendor/web-app/agent/chatkit/transport.js",
        "vendor/lightweight-charts/lightweight-charts.standalone.production.js",
        "vendor/xpert-chatkit/index.html",
        "katex/katex.min.css",
    ):
        assert web_app_static_file(relative)[0]
    with pytest.raises(ValueError, match="outside the React Web application"):
        web_app_static_file("vendor/chart-workbench/chart-workbench.js")
    for relative in (
        "../secrets.txt",
        "research.html",
        "module-manifest.json",
        "catalog/products.js",
        "workbench/test-settings.js",
        "settings/settings.js",
        "compat/core/module-loader.js",
        "compat/core/shared-ui.js",
        "compat/profile/agent-chat.js",
        "compat/module-manifest.json",
        "compat/core/price-chart.js",
        "compat-static/../../research.html",
        "compat-static/test-modules/factor-evaluation/results/model.js",
        "compat-static/core/price-chart.js",
        "compat-static/app/route-presentation.js",
        "compat-static/core/factor-param-contract.js",
        "compat-static/core/help-launcher.js",
        "compat-static/core/highcharts-range-loader.js",
        "compat-static/core/hover-tooltip.js",
        "compat-static/core/i18n.js",
        "compat-static/core/icons.js",
        "compat-static/core/page-state.js",
        "compat-static/core/test-type-registry.js",
        "vendor/web-app/source-map.js",
        "vendor/web-app/artifact-frame.html",
        "vendor/bootstrap/bootstrap.bundle.min.js",
        "vendor/cytoscape/cytoscape.min.js",
        "vendor/fancytree/jquery.fancytree-all-deps.min.js",
        "vendor/highcharts/highstock.min.js",
        "vendor/highlight/highlight.min.js",
        "vendor/jquery/jquery-3.6.0.min.js",
        "vendor/sortablejs/Sortable.min.js",
    ):
        with pytest.raises(ValueError):
            web_app_static_file(relative)
    versions = assets.web_app_asset_versions()
    assert not any(name.startswith("vendor/xpert-chatkit/") for name in versions)


def test_app_static_route_compresses_exact_version_and_revalidates_other_requests():
    relative = "vendor/web-app/loader.js"
    body, content_type = web_app_static_file(relative)
    version = assets.web_app_asset_versions()[relative]

    handler = _Handler("gzip")
    assert CoreGetRoutesMixin._get_entry_routes(
        handler, urlparse(f"/app-static/{relative}?v={version}"),
    )
    assert handler.status == 200
    assert handler.header("Content-Type") == content_type
    assert handler.header("Content-Encoding") == "gzip"
    assert handler.header("Cache-Control") == "public, max-age=31536000, immutable"
    assert gzip.decompress(handler.wfile.getvalue()) == body

    handler = _Handler("")
    assert CoreGetRoutesMixin._get_entry_routes(
        handler, urlparse(f"/app-static/{relative}?v=stale"),
    )
    assert handler.status == 200
    assert handler.header("Content-Encoding") is None
    assert handler.header("Cache-Control") == "no-cache"
    assert handler.wfile.getvalue() == body


def test_legacy_static_module_route_is_retired():
    for path in (
        "/research-static/research.html",
        "/research-static/module-manifest.json",
        "/research-static/core/shared-ui.js",
        "/research-static/__groups__/core,profile",
        "/compat-static/module-manifest.json",
        "/compat-static/core/module-loader.js",
    ):
        handler = _Handler("")
        assert CoreGetRoutesMixin._get_entry_routes(handler, urlparse(path))
        assert handler.status == 404
        assert not handler.wfile.getvalue()


def test_legacy_page_paths_redirect_to_the_single_react_shell():
    for path in (
        "/", "/research", "/researches", "/jobs", "/products",
        "/profiles", "/settings", "/ic-test", "/factor-series",
        "/backtest", "/test-templates", "/ic-test/legacy-session",
        "/backtest/legacy-run", "/test-templates/legacy-template",
    ):
        handler = _Handler("")
        assert CoreGetRoutesMixin._get_session_and_shell_routes(handler, urlparse(path))
        assert handler.status == 302
        assert handler.header("Location") == "/app"
        assert handler.header("Cache-Control") == "no-store"


def test_app_trailing_slash_redirect_preserves_react_launch_intent():
    for suffix in ("", "?page=factors&object_ref=factor%3Av2%3Aabc&scope="):
        handler = _Handler("")
        assert CoreGetRoutesMixin._get_session_and_shell_routes(handler, urlparse(f"/app/{suffix}"))
        assert handler.status == 302
        assert handler.header("Location") == f"/app{suffix}"
        assert handler.header("Cache-Control") == "no-store"
        assert not handler.wfile.getvalue()


def test_react_shell_and_service_worker_remain_available():
    shell = _Handler("")
    assert CoreGetRoutesMixin._get_session_and_shell_routes(shell, urlparse("/app"))
    assert shell.status == 200
    assert b"data-tr-web-app" in shell.wfile.getvalue()
    assert b"/app-static/vendor/web-app/loader.js" in shell.wfile.getvalue()

    worker = _Handler("")
    assert CoreGetRoutesMixin._get_session_and_shell_routes(worker, urlparse("/sw.js"))
    assert worker.status == 200
    assert worker.header("Service-Worker-Allowed") == "/"
    assert b"/app-static/vendor/web-app/desktop.js" in worker.wfile.getvalue()

    manifest, content_type = web_app_static_file("vendor/web-app/manifest.webmanifest")
    assert json.loads(manifest)["start_url"] == "/app"
    assert content_type == "application/manifest+json"


def test_agent_chat_bridge_assets_use_only_the_app_static_path():
    relative = "vendor/web-app/agent/chatkit/mount.js"
    body, content_type = web_app_static_file(relative)
    version = assets.web_app_asset_versions()[relative]

    handler = _Handler("")
    assert CoreGetRoutesMixin._get_entry_routes(
        handler, urlparse(f"/app-static/{relative}?v={version}"),
    )
    assert handler.status == 200
    assert handler.header("Content-Type") == content_type
    assert handler.header("Cache-Control") == "public, max-age=31536000, immutable"
    assert handler.wfile.getvalue() == body

    handler = _Handler("")
    assert CoreGetRoutesMixin._get_entry_routes(
        handler, urlparse("/compat-static/core/module-loader.js")
    )
    assert handler.status == 404
    assert not handler.wfile.getvalue()
