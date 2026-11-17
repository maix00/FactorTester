"""Application navigation HTTP client methods."""

from __future__ import annotations

from typing import Any

from .client_base import ClientMixinBase


class NavigationClientMixin(ClientMixinBase):
    def list_modules(self) -> list[dict[str, Any]]:
        data = self._expect_success(self.session.get("/api/modules"))
        modules = data.get("modules")
        if not isinstance(modules, list):
            raise ValueError("服务器 home modules 响应格式错误")
        return [
            {
                "key": str(module.get("id") or ""),
                "label": module.get("title") or module.get("id"),
                "kind": "module",
                "path": module.get("path"),
                "description": module.get("desc"),
            }
            for module in modules
            if module.get("id") and (module.get("sidebarVisible") or module.get("homeVisible"))
        ]
