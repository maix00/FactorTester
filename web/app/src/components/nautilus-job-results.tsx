import React from "react";
import { DownloadOutlined } from "@ant-design/icons";
import { Button, Tabs, Typography } from "antd";
import type { TableProps } from "antd";
import { useTranslation } from "react-i18next";
import type { JobReference } from "../job-model.ts";
import { TRDataTable } from "./data-table.tsx";
import { ReplaySignalView } from "../job-results/replay-signal-view.tsx";
import { hasReplaySignals } from "../job-results/replay-signals.ts";
import { RESTING_PRICES_FILE } from "../job-results/replay-resting-prices.ts";
import { ReplayMarketView } from "../job-results/replay-market-view.tsx";
import { MARKET_BARS_MANIFEST } from "../job-results/replay-market.ts";
import { ExecutionLedgerView } from "../job-results/execution-ledger-view.tsx";
import { executionLedgerFiles } from "../job-results/execution-ledger.ts";
import { EquityCurveView } from "../job-results/equity-curve-view.tsx";
import { JobHtmlReport } from "./job-html-report.tsx";
import "./nautilus-job-results.css";

const SEGMENTS = ["full", "in_sample", "out_of_sample"] as const;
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
const TEARSHEET = "tearsheet.html";
const PORTFOLIO_EQUITY = "portfolio_equity.json";

export function hasNautilusReportFiles(names: string[], result: unknown): boolean {
  const report = reportOf(result);
  return names.includes(PORTFOLIO_EQUITY) || names.includes(TEARSHEET) || names.includes("nautilus_receipt.json") || names.includes(MARKET_BARS_MANIFEST) || hasReplaySignals(names) ||
    Boolean(report && (report.return_segments || report.turnover || Object.keys(executionLedgerFiles(names)).length));
}

function reportOf(result: unknown): NativeReport | undefined {
  if (!result || typeof result !== "object" || !("reports" in result)) return undefined;
  const report = result.reports;
  if (!report || typeof report !== "object" || !("engine" in report) || report.engine !== "nautilus_trader") return undefined;
  return report as NativeReport;
}

function ReportTable<T extends object>({ rows, columns, rowKey }: {
  rows: T[]; columns: TableProps<T>["columns"]; rowKey: TableProps<T>["rowKey"];
}): React.ReactElement {
  return <TRDataTable rows={rows} columns={columns} rowKey={rowKey}
    pagination={{ page: 1, pageSize: rows.length, total: rows.length, hideOnSinglePage: true, onChange: () => {} }} />;
}

export function NautilusJobResults({ job, result, files, download }: {
  job: JobReference; result: unknown; files: string[]; download: (name: string) => void;
}): React.ReactElement {
  const { t, i18n } = useTranslation();
  const report = reportOf(result);
  const segments = SEGMENTS.flatMap(segment => {
    const row = report?.return_segments?.[segment];
    return row ? [{ ...row, segment }] : [];
  });
  const accounts = Array.isArray(report?.turnover?.accounts) ? report.turnover.accounts : [];
  const retainedFiles = files.flatMap(name => {
    const label = FILE_LABELS[name.replace(/\.gz$/, "")];
    return typeof label === "string" ? [{ name, label }] : [];
  });
  const percent = new Intl.NumberFormat(i18n.language, { style: "percent", maximumFractionDigits: 2 });
  const decimal = new Intl.NumberFormat(i18n.language, { maximumFractionDigits: 2 });
  const format = (value: unknown, formatter: Intl.NumberFormat) => (
    typeof value === "number" && Number.isFinite(value) ? formatter.format(value) : "—"
  );
  const tabs = [];
  if (segments.length || accounts.length) {
    tabs.push({ key: "statistics", label: t("nautilusReport.statistics"), children:
      <div className="tr-nautilus-statistics">
        {segments.length ? <section aria-label={t("nautilusReport.samples")}>
          <Typography.Title level={5}>{t("nautilusReport.samples")}</Typography.Title>
          {report?.evaluation_split_date ? <Typography.Text type="secondary">
            {t("nautilusReport.splitDate", { date: report.evaluation_split_date })}
          </Typography.Text> : null}
          <ReportTable rows={segments} rowKey="segment" columns={[
            { title: t("nautilusReport.scope"), dataIndex: "segment", render: segment => t(`nautilusReport.${segment}`) },
            { title: t("nautilusReport.observations"), dataIndex: "observations", align: "right" },
            { title: t("nautilusReport.sharpe"), align: "right", render: (_, row) => format(row.statistics?.["Sharpe Ratio (252 days)"], decimal) },
            { title: t("nautilusReport.maxDrawdown"), align: "right", render: (_, row) => format(row.statistics?.["Max Drawdown"], percent) },
          ]} />
        </section> : null}
        {accounts.length ? <section aria-label={t("nautilusReport.turnover")}>
          <Typography.Title level={5}>{t("nautilusReport.turnover")}</Typography.Title>
          <ReportTable rows={accounts} rowKey="account_id" columns={[
            { title: t("nautilusReport.account"), dataIndex: "account_id" },
            { title: t("nautilusReport.fillDays"), dataIndex: "fill_days", align: "right" },
            { title: t("nautilusReport.observations"), dataIndex: "observations", align: "right" },
            { title: t("nautilusReport.averageTurnover"), dataIndex: "average", align: "right", render: value => format(value, percent) },
          ]} />
        </section> : null}
      </div>,
    });
  }
  if (files.includes(PORTFOLIO_EQUITY)) tabs.push({
    key: "portfolio-equity", label: t("historicalEquity.title"),
    children: <EquityCurveView job={job} artifact={PORTFOLIO_EQUITY} />,
  });
  if (files.includes(TEARSHEET)) tabs.push({
    key: "tearsheet", label: t("nautilusReport.tearsheet"), children: <JobHtmlReport job={job} name={TEARSHEET} />,
  });
  const executionFiles = executionLedgerFiles(files);
  const signals = hasReplaySignals(files);
  if (files.includes(MARKET_BARS_MANIFEST)) tabs.push({
    key: "market", label: t("replayMarket.title"), children: <ReplayMarketView job={job} files={files}
      fills={executionFiles.fills} resting={files.includes(RESTING_PRICES_FILE)} signals={signals} expectedHash={result && typeof result === "object" &&
        "market_inputs_sha256" in result && typeof result.market_inputs_sha256 === "string" ? result.market_inputs_sha256 : undefined} />,
  });
  if (signals) tabs.push({ key: "factor-series", label: t("replaySignals.title"), children: <ReplaySignalView job={job} /> });
  if (Object.keys(executionFiles).length) tabs.push({
    key: "execution", label: t("executionLedger.title"),
    children: <ExecutionLedgerView job={job} files={executionFiles} download={download} />,
  });
  if (retainedFiles.length) tabs.push({ key: "ledgers", label: t("nautilusReport.ledgers"), children:
    <div className="tr-job-file-table"><ReportTable rows={retainedFiles} rowKey="name" columns={[
      { title: t("nautilusReport.ledger"), dataIndex: "label", render: label => t(label) },
      { title: t("jobs.artifactName"), dataIndex: "name", render: name => <span className="tr-job-file-name">{name}</span> },
      { title: t("jobs.action"), key: "download", align: "right", width: 80, render: (_, row) => (
        <Button type="text" size="small" icon={<DownloadOutlined />} title={t("jobs.download")}
          aria-label={`${t("jobs.download")} ${t(row.label)}`} onClick={() => download(row.name)} />
      ) },
    ]} /></div>,
  });
  if (tabs.length === 1) {
    const [tab] = tabs;
    if (tab.key === "portfolio-equity") return tab.children;
    return <section className="tr-nautilus-only" aria-label={tab.label}>
      <Typography.Title level={5}>{tab.label}</Typography.Title>
      {tab.children}
    </section>;
  }
  return <Tabs className="tr-nautilus-tabs" destroyOnHidden items={tabs} />;
}
