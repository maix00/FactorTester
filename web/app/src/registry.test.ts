import assert from "node:assert/strict";
import test from "node:test";
import { BUILTIN_PAGES, getPage, pagesForAdminCapabilities, pagesForScope, registerPage } from "./registry.ts";

test("builtin pages preserve desktop/mobile scopes", () => {
  for (const page of BUILTIN_PAGES) registerPage(page);
  assert.equal(getPage("more")?.scope, "mobile");
  const desktop = pagesForScope("desktop").filter((page) => page.sidebarVisible !== false);
  assert.ok(["products", "factors", "strategies", "test-bench"].every((id) => desktop.some((page) => page.id === id)));
  assert.ok(!desktop.some((page) => ["configuration", "jobs"].includes(page.id)));
  assert.ok(desktop.some((page) => page.id === "technical-docs"));
  assert.ok(!desktop.some((page) => page.id === "account" || page.id === "settings"));
  assert.deepEqual(pagesForScope("mobile").filter((page) => page.mobileTab).map((page) => page.id), ["research", "test-bench", "trading", "more"]);
});

test("duplicate page ids are rejected", () => {
  assert.throws(() => registerPage(BUILTIN_PAGES[0]), /duplicate page id/);
});

test("admin-only pages are hidden until the matching Keycloak capability is present", () => {
  assert.ok(!pagesForAdminCapabilities("desktop").some((page) => page.id === "admin"));
  assert.ok(!pagesForAdminCapabilities("mobile", ["admin_console:read"]).some((page) => page.id === "admin"));
  assert.ok(pagesForAdminCapabilities("desktop", ["admin_console:manage"]).some((page) => page.id === "admin"));
  assert.ok(pagesForAdminCapabilities("mobile", ["admin_console:manage"]).some((page) => page.id === "admin"));
  assert.ok(pagesForAdminCapabilities("desktop", ["federation:manage"]).some((page) => page.id === "admin"));
  assert.ok(pagesForAdminCapabilities("mobile", ["federation:manage"]).some((page) => page.id === "admin"));
  assert.ok(pagesForAdminCapabilities("desktop", ["identity:manage"]).some((page) => page.id === "admin"));
  assert.ok(pagesForAdminCapabilities("mobile", ["identity:manage"]).some((page) => page.id === "admin"));
});

test("registered pages have presentation metadata without legacy URL routes", () => {
  for (const page of BUILTIN_PAGES) {
    assert.ok(page.title.length > 0);
    assert.ok(page.icon);
    assert.ok(page.icon.length > 0);
    assert.equal("route" in page, false);
  }
  assert.ok(pagesForScope("mobile").some((page) => page.id === "settings"));
  assert.ok(!pagesForScope("desktop").some((page) => page.id === "account"));
  assert.equal(getPage("technical-docs")?.title, "技术文档");
});
