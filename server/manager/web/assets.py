"""React Web application assets and research event fan-out for Manager."""

from __future__ import annotations

import hashlib
import html
import json
import mimetypes
import time
import threading
from functools import lru_cache
from pathlib import Path
from typing import Iterable


_REPO_ROOT = Path(__file__).resolve().parents[3]
WEB_APP_ROOT = _REPO_ROOT / "static" / "vendor" / "web-app"
_VENDOR_ROOT = _REPO_ROOT / "static" / "vendor"
_LEGACY_WEB_COMPAT_ROOT = _VENDOR_ROOT / "legacy-web-compat"
_KATEX_ROOT = _REPO_ROOT / "apple" / "Resources" / "ThirdParty" / "KaTeX"
_APP_BASE_CSS = WEB_APP_ROOT / "base.css"

# The React shell has a small set of first-party entry assets. Keep these
# explicit so the retired IIFE tree cannot become reachable through a broad
# static-directory rule.
_APP_ROOT_ASSETS = frozenset({
    "loader.js", "desktop.js", "mobile.js", "desktop.css", "mobile.css",
    "manifest.webmanifest", "artifact-frame.js", "sw.js",
    "configuration-code.css", "configuration-code.js",
    "configuration-editor-worker.js", "configuration-json-worker.js",
    "network-topology.en.svg", "network-topology.zh.svg",
})
_LEGACY_WEB_COMPAT_ASSETS = frozenset({
    "compat-static/module-manifest.json",
    "compat-static/app/route-presentation.js",
    "compat-static/core/factor-param-contract.js",
    "compat-static/core/help-launcher.js",
    "compat-static/core/highcharts-range-loader.js",
    "compat-static/core/hover-tooltip.js",
    "compat-static/core/i18n.js",
    "compat-static/core/icons.js",
    "compat-static/core/module-loader.js",
    "compat-static/core/page-state.js",
    "compat-static/core/price-chart.js",
    "compat-static/core/shared-ui.js",
    "compat-static/core/test-type-registry.js",
    "compat-static/profile/agent-chat.js",
    "compat-static/profile/agent-runtime-controls.js",
    "compat-static/profile/chatkit-adapter.js",
    "compat-static/profile/chatkit-conversations.js",
    "compat-static/profile/chatkit-event-source.js",
    "compat-static/profile/chatkit-protocol.js",
    "compat-static/profile/chatkit-stream.js",
    "compat-static/profile/xpert-transport.js",
    "compat-static/test-modules/factor-evaluation/results/model.js",
})
_VERSIONED_APP_ASSETS = tuple(sorted(
    {"base.css", *(f"vendor/web-app/{name}" for name in _APP_ROOT_ASSETS)}
    | {f"{name}" for name in _LEGACY_WEB_COMPAT_ASSETS}
))


class PublicResearchEvents:
    """One process-local invalidation stream; report data remains on disk."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._revision = 0
        self._publications: set[str] = set()

    def notify(self, publication_ids: Iterable[str]) -> int:
        with self._condition:
            self._revision += 1
            self._publications.update(str(item) for item in publication_ids)
            self._condition.notify_all()
            return self._revision

    def wait(self, after: int, timeout: float = 20.0) -> tuple[int, set[str]]:
        with self._condition:
            if self._revision <= after:
                self._condition.wait(timeout)
            return self._revision, set(self._publications)

    def acknowledge(self, revision: int) -> None:
        with self._condition:
            if revision == self._revision:
                self._publications.clear()


def _safe_asset_path(relative: str) -> tuple[str, Path]:
    value = str(relative or "").lstrip("/")
    if not value or ".." in value.split("/"):
        raise ValueError("Web app asset path is invalid")
    if value == "base.css":
        name, path = value, _APP_BASE_CSS
    elif value.startswith("vendor/web-app/") and value.removeprefix("vendor/web-app/") in _APP_ROOT_ASSETS:
        name = value.removeprefix("vendor/web-app/")
        path = WEB_APP_ROOT / name
    elif value in _LEGACY_WEB_COMPAT_ASSETS:
        name = value
        path = _LEGACY_WEB_COMPAT_ROOT / value.removeprefix("compat-static/")
    elif value.startswith(("vendor/chart-workbench/", "vendor/lightweight-charts/", "vendor/xpert-chatkit/")):
        relative = value.removeprefix("vendor/")
        name = value
        path = _VENDOR_ROOT / relative
    elif value.startswith("katex/"):
        name = value
        path = _KATEX_ROOT / value.removeprefix("katex/")
    else:
        raise ValueError("asset is outside the React Web application")
    resolved = path.resolve()
    roots = tuple(root.resolve() for root in (
        WEB_APP_ROOT, _LEGACY_WEB_COMPAT_ROOT, _VENDOR_ROOT, _KATEX_ROOT,
    ))
    root = next((candidate for candidate in roots if candidate == resolved or candidate in resolved.parents), None)
    if root is None or not resolved.is_file() or name == "vendor/web-app/index.html":
        raise ValueError("declared Web app asset was not found")
    return name, resolved


def web_app_static_file(relative: str) -> tuple[bytes, str]:
    """Read one allow-listed React asset; legacy IIFE assets are never served."""
    _name, path = _safe_asset_path(relative)
    content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if path.suffix.lower() == ".webmanifest":
        content_type = "application/manifest+json"
    return path.read_bytes(), content_type


def _asset_files() -> tuple[tuple[str, Path], ...]:
    files = []
    for name in _VERSIONED_APP_ASSETS:
        _asset_name, path = _safe_asset_path(name)
        files.append((name, path))
    return tuple(files)


@lru_cache(maxsize=64)
def _asset_digest(path: str, mtime_ns: int, size: int) -> str:
    del mtime_ns, size  # Cache keys invalidate the digest without retaining bytes.
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def web_app_asset_versions() -> dict[str, str]:
    """Return file hashes for cacheable React assets without copying payloads."""
    versions = {}
    for name, path in _asset_files():
        stat = path.stat()
        versions[name] = _asset_digest(str(path), stat.st_mtime_ns, stat.st_size)
    return versions


def web_app_asset_version(relative: str) -> str:
    """Hash only the requested asset for cache policy on static GETs."""
    _name, path = _safe_asset_path(relative)
    stat = path.stat()
    return _asset_digest(str(path), stat.st_mtime_ns, stat.st_size)


def asset_revision() -> str:
    """Revision used by desktop clients to detect React asset updates."""
    index = (WEB_APP_ROOT / "index.html").resolve(strict=True)
    stat = index.stat()
    index_digest = _asset_digest(str(index), stat.st_mtime_ns, stat.st_size)
    payload = json.dumps(
        {"index": index_digest, "assets": web_app_asset_versions()},
        sort_keys=True, separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def web_app_shell_bytes() -> bytes:
    """Render the React shell with immutable versions on its entry assets."""
    versions = web_app_asset_versions()
    body = (WEB_APP_ROOT / "index.html").read_text(encoding="utf-8")
    version_json = html.escape(
        json.dumps(versions, sort_keys=True, separators=(",", ":")), quote=True,
    )
    body = body.replace(
        "data-tr-web-app",
        f'data-tr-web-app data-tr-asset-versions="{version_json}"', 1,
    )
    for url, key in (
        ("/app-static/vendor/web-app/loader.js", "vendor/web-app/loader.js"),
        ("/app-static/vendor/web-app/manifest.webmanifest", "vendor/web-app/manifest.webmanifest"),
        ("/app-static/base.css", "base.css"),
    ):
        original = f'{url}"'
        if original not in body:
            raise RuntimeError(f"React shell is missing asset URL: {url}")
        body = body.replace(original, f'{url}?v={versions[key]}"', 1)
    return body.encode("utf-8")


def web_app_frame_bytes() -> bytes:
    version = web_app_asset_versions()["vendor/web-app/artifact-frame.js"]
    body = (WEB_APP_ROOT / "artifact-frame.html").read_bytes()
    return body.replace(
        b"/app-static/vendor/web-app/artifact-frame.js\"",
        f'/app-static/vendor/web-app/artifact-frame.js?v={version}"'.encode("ascii"),
    )


def sse_payload(revision: int, publication_ids: set[str]) -> bytes:
    return (
        f"id: {revision}\n"
        "event: report-generation\n"
        f"data: {json.dumps({'publication_ids': sorted(publication_ids)})}\n\n"
    ).encode("utf-8")


def heartbeat() -> bytes:
    return f": keepalive {int(time.time())}\n\n".encode("ascii")
