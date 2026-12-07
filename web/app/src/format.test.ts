import assert from "node:assert/strict";
import test from "node:test";

const saved = new Map<string, string>();
(globalThis as any).localStorage = {
  getItem: (key: string) => saved.get(key) ?? null,
  setItem: (key: string, value: string) => saved.set(key, value),
};
(globalThis as any).document = { documentElement: { lang: "" } };

test("Intl formatting follows the selected language and explicit time zone", async () => {
  saved.set("tr.language", "en");
  const { default: i18n } = await import("./i18n.ts");
  const { formatDate, formatMoney, formatNumber } = await import("./format.ts");
  assert.equal(formatNumber(1234.5, { maximumFractionDigits: 1 }), "1,234.5");
  assert.match(formatMoney(1234.5, "USD"), /1,234\.50/);
  const date = formatDate("2026-10-25T12:00:00Z", { timeZone: "UTC", dateStyle: "short" });
  assert.match(date, /10\/25\/26/);
  await i18n.changeLanguage("zh");
  assert.match(formatDate("2026-10-25T12:00:00Z", { timeZone: "UTC", dateStyle: "short" }), /2026\/10\/25/);
});


test("Manager Unix seconds and explicit milliseconds show the same instant", async () => {
  const { formatDate } = await import("./format.ts");
  const options = { timeZone: "UTC", dateStyle: "short", timeStyle: "medium" } as const;
  const millis = Date.parse("2026-10-28T16:16:09Z");
  const expected = formatDate(new Date(millis), options);
  assert.equal(formatDate(millis / 1000, options), expected);
  assert.equal(formatDate(millis, options, "milliseconds"), expected);
  assert.equal(formatDate("2026-10-28T16:16:09Z", options), expected);
  assert.equal(formatDate("bad timestamp", options), "—");
});

test("visitor display clock follows device and explicit zones across DST; civil dates stay dates", async () => {
  const { default: i18n } = await import("./i18n.ts");
  await i18n.changeLanguage("en");
  const { formatDate, dateFormatter } = await import("./format.ts");
  const originalZone = process.env.TZ;
  const options = { hour: "2-digit", minute: "2-digit", hourCycle: "h23" } as const;
  try {
    for (const [zone, before, after, first, second] of [
      ["America/New_York", "2026-03-08T06:59:00Z", "2026-03-08T07:00:00Z", "01:59", "03:00"],
      ["Europe/Paris", "2026-03-29T00:59:00Z", "2026-03-29T01:00:00Z", "01:59", "03:00"],
      ["Asia/Taipei", "2026-03-08T06:59:00Z", "2026-03-08T07:00:00Z", "14:59", "15:00"],
    ]) {
      process.env.TZ = zone;
      assert.equal(formatDate(before, options), first);
      assert.equal(formatDate(after, options), second);
      assert.equal(formatDate(after, { ...options, timeZone: "UTC" }), after.slice(11, 16));
      assert.equal(formatDate("2026-03-08", { dateStyle: "short", timeZone: zone }), "3/8/26");
      assert.equal(formatDate("2026-02-30"), "—");
      assert.strictEqual(dateFormatter(options), dateFormatter({ ...options }));
    }
    process.env.TZ = "America/New_York";
    assert.equal(formatDate("2026-11-01T05:30:00Z", options), "01:30");
    assert.equal(formatDate("2026-11-01T06:30:00Z", options), "01:30");
  } finally {
    if (originalZone === undefined) delete process.env.TZ;
    else process.env.TZ = originalZone;
  }
});
