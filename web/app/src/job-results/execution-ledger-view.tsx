import React, { useEffect, useRef, useState } from "react";
import { DownloadOutlined } from "@ant-design/icons";
import { Alert, Button, Input, Segmented, Space, Tag, Timeline } from "antd";
import type { TableProps } from "antd";
import { useTranslation } from "react-i18next";
import { TRDataTable } from "../components/data-table.tsx";
import { jobURL, type JobReference } from "../job-model.ts";
import { LEDGER_KINDS, ledgerTimestamp, openExecutionLedger, type LedgerKind, type LedgerRow } from "./execution-ledger.ts";
import { LedgerPager, type LedgerPage } from "./ledger-pages.ts";
import "./execution-ledger.css";

export function ExecutionLedgerView({ job, files, download }: {
  job: JobReference; files: Partial<Record<LedgerKind, string>>; download: (name: string) => void;
}): React.ReactElement {
  const { t } = useTranslation();
  const kinds = LEDGER_KINDS.filter(kind => files[kind]);
  const [preferred, setPreferred] = useState<LedgerKind>("orders");
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState<string>();
  const kind = files[preferred] ? preferred : kinds[0];
  const name = kind && files[kind];
  if (!name) return <></>;

  return <section className="tr-execution-ledger" aria-label={t("executionLedger.title")}>
    <div className="tr-ledger-toolbar">
      {kinds.length > 1 ? <Segmented<LedgerKind> aria-label={t("nautilusReport.ledger")} value={kind}
        options={kinds.map(value => ({ value, label: t(`nautilusReport.${value}`) }))}
        onChange={setPreferred} /> : null}
      <Input.Search allowClear aria-label={t("executionLedger.filter")} placeholder={t("executionLedger.filter")}
        maxLength={160} value={input} onChange={event => setInput(event.target.value)}
        onSearch={value => { setQuery(value.trim()); setOrder(undefined); }} />
      <Button icon={<DownloadOutlined />} onClick={() => download(name)}>{t("jobs.download")}</Button>
    </div>
    {order ? <Tag closable onClose={() => setOrder(undefined)}>{order}</Tag> : null}
    <LedgerTable key={JSON.stringify([jobURL(job), name, query, order])} job={job} name={name} kind={kind}
      query={order ? "" : query} order={order} onOrder={kind === "orders" && (files.events || files.fills) ? {
        view: files.events ? "events" : "fills",
        select: id => {
          setPreferred(files.events ? "events" : "fills");
          setInput("");
          setQuery("");
          setOrder(id);
        },
      } : undefined} />
  </section>;
}

function timeLabel(utc: string): string {
  return utc.replace("T", " ").replace(/(\.\d*?[1-9])0+Z$|\.0+Z$|Z$/, "$1");
}

function OrderEventTimeline({ rows }: { rows: LedgerRow[] }): React.ReactElement {
  const { t } = useTranslation();
  return <Timeline className="tr-order-timeline" items={rows.map(row => {
    const event = row.event_type || "—";
    const utc = ledgerTimestamp(row.timestamp);
    const color = event === "OrderFilled" ? "green" : /Rejected$|Denied$/.test(event) ? "red" : undefined;
    return { key: row.index, color, children: <div className="tr-order-timeline-row">
      <div className="tr-order-timeline-heading">
        <strong>{t(`executionLedger.eventNames.${event}`, { defaultValue: event })}</strong>
        {utc ? <time dateTime={utc} title={t("executionLedger.timestamp")}>{timeLabel(utc)}</time> : null}
      </div>
      {row.quantity && row.price ? <span>{t("executionLedger.fillPrice", { quantity: row.quantity, price: row.price })}</span> : null}
      {row.reason ? <span className="tr-ledger-reason">{row.reason}</span> : null}
    </div> };
  })} />;
}

function LedgerTable({ job, name, kind, query, order, onOrder }: {
  job: JobReference; name: string; kind: LedgerKind; query: string; order?: string; onOrder?: { view: "events" | "fills"; select: (id: string) => void };
}): React.ReactElement {
  const { t } = useTranslation();
  const [snapshot, setSnapshot] = useState<LedgerPage & { page: number }>({ page: 1, rows: [], hasMore: false });
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [epoch, setEpoch] = useState(0);
  const current = useRef<{ pager: LedgerPager; signal: AbortSignal; busy: boolean } | null>(null);

  const move = async (page: number): Promise<void> => {
    const state = current.current;
    if (!state || state.busy || page < 1) return;
    state.busy = true;
    setBusy(true);
    try {
      const data = await state.pager.get(page);
      if (!state.signal.aborted) setSnapshot({ ...data, page });
    } catch (reason) {
      if (!state.signal.aborted) setError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      state.busy = false;
      if (!state.signal.aborted) setBusy(false);
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    const pager = new LedgerPager(() => openExecutionLedger(job, name, kind, { query, order }, controller.signal));
    current.current = { pager, signal: controller.signal, busy: false };
    setError("");
    void move(1);
    return () => {
      controller.abort();
      current.current = null;
      void pager.close().catch(() => {});
    };
  }, [epoch]); // The parent key fixes the complete Job, ledger and filter identity for this instance.

  const cell = (key: keyof LedgerRow, title: string, align?: "right"): NonNullable<TableProps<LedgerRow>["columns"]>[number] => ({
    key, dataIndex: key, title, align, render: value => value || "—",
  });
  const columns: TableProps<LedgerRow>["columns"] = [
    { title: t("executionLedger.orderID"), key: "client_order_id", render: (_, row) => {
      const id = row.client_order_id;
      return id && onOrder ? <Button type="link" size="small" className="tr-ledger-order"
        aria-label={t(onOrder.view === "events" ? "executionLedger.orderEvents" : "executionLedger.orderFills", { id })}
        onClick={() => onOrder.select(id)}>{id}</Button> : id || "—";
    } },
    ...(kind === "events" ? [
      cell("sequence", t("executionLedger.sequence"), "right"),
      cell("event_type", t("executionLedger.eventType")),
    ] : []),
    cell("instrument_id", t("executionLedger.instrument")),
    cell("side", t("executionLedger.side")),
    cell("quantity", t("executionLedger.quantity"), "right"),
    cell("price", t("executionLedger.price"), "right"),
    ...(kind === "orders" ? [
      cell("filled_qty", t("executionLedger.filled"), "right"), cell("status", t("jobs.status")),
    ] : [cell("trade_id", t("executionLedger.tradeID"))]),
    ...(kind === "events" ? [{
      title: t("executionLedger.reason"), key: "reason",
      render: (_: unknown, row: LedgerRow) => row.reason ? <span className="tr-ledger-reason">{row.reason}</span> : "—",
    }] : []),
    { title: t("executionLedger.timestamp"), key: "timestamp", render: (_, row) => {
      const utc = ledgerTimestamp(row.timestamp);
      return utc ? timeLabel(utc) : "—";
    } },
    cell("strategy_id", t("configuration.strategy")),
    cell("account_id", t("nautilusReport.account")),
  ];

  const failure = error ? <Alert showIcon type="error" message={t("executionLedger.loadFailed")} description={error}
    action={<Button size="small" onClick={() => setEpoch(value => value + 1)}>{t("retry")}</Button>} /> : null;
  if (failure && !snapshot.rows.length) return failure;

  return <>
    {failure}
    {kind === "events" && order && snapshot.rows.length ? <OrderEventTimeline rows={snapshot.rows} /> : <TRDataTable
      rows={snapshot.rows} rowKey="index" columns={columns} loading={busy} empty={t("executionLedger.empty")}
      pagination={{
        page: 1, pageSize: Math.max(1, snapshot.rows.length), total: snapshot.rows.length,
        hideOnSinglePage: true, onChange: () => {},
      }} />}
    {snapshot.page > 1 || snapshot.hasMore ? <nav className="tr-ledger-navigation" aria-label={t("pagination.label")}>
      <Space size={8}>
        <Button size="small" disabled={busy || !!error || snapshot.page <= 1} onClick={() => void move(snapshot.page - 1)}>{t("pagination.previous")}</Button>
        <span>{t("pagination.page", { page: snapshot.page })}</span>
        <Button size="small" disabled={busy || !!error || !snapshot.hasMore} onClick={() => void move(snapshot.page + 1)}>{t("pagination.next")}</Button>
      </Space>
    </nav> : null}
  </>;
}
