import { MARKET_BARS_MANIFEST } from "./replay-market.ts";
import { hasReplaySignals } from "./replay-signals.ts";

export const SEGMENTS = ["full", "in_sample", "out_of_sample"] as const;
type Segment = (typeof SEGMENTS)[number];
type ReturnStatistics = { observations: number; statistics: Record<string, number | null> };
type Turnover = { account_id: string; fill_days: number; observations: number; average: number | null };
type NativeReport = {
  engine: "nautilus_trader";
  evaluation_split_date?: string;
  return_segments?: Partial<Record<Segment, ReturnStatistics>>;
  turnover?: { accounts: Turnover[] };
};
const FILE_LABELS: Record<string, string> = {
  "orders.csv": "nautilusReport.orders", "fills.csv": "nautilusReport.fills",
  "order_events.csv": "nautilusReport.events",
  "resting_prices.csv": "replayMarket.resting",
  "positions.csv": "nautilusReport.positions", "account.csv": "nautilusReport.account",
  "turnover.csv": "nautilusReport.turnover", "nautilus_receipt.json": "nautilusReport.receipt",
};
export const TEARSHEET = "tearsheet.html";
export const PORTFOLIO_EQUITY = "portfolio_equity.json";

export function nativeReportDownloads(files: string[]): { name: string; label: string }[] {
  return files.flatMap(name => {
    const label = FILE_LABELS[name.replace(/\.gz$/, "")];
    return typeof label === "string" ? [{ name, label }] : [];
  });
}

export function hasNautilusReportFiles(names: string[], result: unknown): boolean {
  if (
    names.includes(PORTFOLIO_EQUITY) || names.includes(TEARSHEET) ||
    names.includes("nautilus_receipt.json") || names.includes(MARKET_BARS_MANIFEST) ||
    hasReplaySignals(names)
  ) return true;
  const report = nativeReportOf(result);
  const native = report || (result && typeof result === "object" &&
    "engine" in result && result.engine === "nautilus_trader");
  return Boolean(report?.return_segments || report?.turnover ||
    (native && nativeReportDownloads(names).length));
}

export function nativeReportOf(result: unknown): NativeReport | undefined {
  if (!result || typeof result !== "object" || !("reports" in result)) return undefined;
  const report = result.reports;
  if (!report || typeof report !== "object" || !("engine" in report) || report.engine !== "nautilus_trader") return undefined;
  return report as NativeReport;
}
