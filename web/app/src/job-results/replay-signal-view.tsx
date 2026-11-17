import React, { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Empty, Select, Space, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { MarketChart } from "../components/market-chart.tsx";
import { jobURL, type JobReference } from "../job-model.ts";
import type { MarketBar, PriceSignal, RangeBand } from "../charts/runtime.ts";
import { LedgerPager, type LedgerPage } from "./ledger-pages.ts";
import { loadReplaySignalLayout, openReplaySignals, replaySignalWindow, type SignalChoice, type SignalLayout, type SignalPoint } from "./replay-signals.ts";
import type { FrozenReplayBar } from "./replay-market.ts";

const EMPTY_BARS: MarketBar[] = [];
const EMPTY_BANDS: RangeBand[] = [];
const noop = (): void => {};
const PAGE_SIZE = 640;

function label(choice: SignalChoice): string {
  const product = choice.product.split("/_products/").at(-1);
  return `${choice.strategy} · ${choice.role} · ${product}`;
}

function useSignalLayout(job: JobReference, enabled: boolean) {
  const key = jobURL(job);
  const [request, setRequest] = useState<{ key: string; layout?: SignalLayout; error?: string }>();
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    void loadReplaySignalLayout(job, controller.signal).then(layout => {
      if (!controller.signal.aborted) setRequest({ key, layout });
    }).catch(reason => {
      if (!controller.signal.aborted) setRequest({ key, error: String(reason.message || reason) });
    });
    return () => controller.abort();
  }, [key, enabled]);
  return enabled && request?.key === key ? request : undefined;
}

function SignalSelect({ choices, value, onChange, overlay }: {
  choices: SignalChoice[]; value?: string; onChange: (value?: string) => void; overlay?: boolean;
}): React.ReactElement {
  const { t } = useTranslation();
  const title = t(overlay ? "replaySignals.overlay" : "replaySignals.choose");
  const options = useMemo(() => choices.map(item => ({
    value: item.id, label: label(item), title: item.product,
  })), [choices]);
  return <Select className="tr-replay-signal-select" aria-label={title} placeholder={title}
    showSearch optionFilterProp="label" allowClear={overlay} value={value} onChange={onChange} options={options} />;
}

export function useReplaySignalOverlay(job: JobReference, enabled: boolean, marketHash: string | undefined,
  instrument: string, selection: string | undefined, setSelection: (value?: string) => void,
  bars?: FrozenReplayBar[]): { control: React.ReactNode; signal?: PriceSignal } {
  const { t } = useTranslation();
  const request = useSignalLayout(job, enabled && !!marketHash);
  const layout = request?.layout;
  const layoutMatches = layout?.marketHash === marketHash && !!marketHash;
  const choices = useMemo(() => layoutMatches && layout ? layout.choices.filter(choice =>
    layout.routes.get(choice.product)?.some(route => route.instrument === instrument)) : [], [layoutMatches, layout, instrument]);
  const choice = choices.find(item => item.id === selection);
  const identity = choice && bars?.length ? JSON.stringify([jobURL(job), instrument, choice.id,
    bars[0].availableNs, bars[bars.length - 1].availableNs]) : undefined;
  const [output, setOutput] = useState<{ identity: string; points?: SignalPoint[]; error?: string }>();
  useEffect(() => {
    if (!layout || !choice || !bars?.length || !identity) return;
    const controller = new AbortController();
    const window = { instrument, start: BigInt(bars[0].availableNs), end: BigInt(bars[bars.length - 1].availableNs) };
    void replaySignalWindow(job, layout, choice, window, controller.signal).then(points => {
      if (!controller.signal.aborted) setOutput({ identity, points });
    }).catch(reason => {
      if (!controller.signal.aborted) setOutput({ identity, error: String(reason.message || reason) });
    });
    return () => controller.abort();
  }, [identity, layout, choice, bars, instrument, job.job_id, job.server_id, job.service_port, job.execution_node_id]);
  const current = identity && output?.identity === identity ? output : undefined;
  const signal = useMemo(() => choice && current?.points?.length ? { label: choice.role, points: current.points } : undefined,
    [choice, current]);
  const error = request?.error || current?.error;
  return {
    signal,
    control: error ? <Alert type="warning" showIcon message={t("replaySignals.failed")} description={error} /> :
      choices.length ? <Space wrap size={8}>
        <SignalSelect choices={choices} value={choice?.id} onChange={setSelection} overlay />
        {identity && !current ? <Spin size="small" /> : null}
        {current?.points?.length === 0 ? <span role="status">{t("replaySignals.emptyWindow")}</span> : null}
      </Space> : null,
  };
}

export function ReplaySignalView({ job }: { job: JobReference }): React.ReactElement {
  const { t } = useTranslation();
  const [selected, setSelected] = useState<string>();
  const request = useSignalLayout(job, true);
  if (request?.error) return <Alert type="error" showIcon message={t("replaySignals.failed")} description={request.error} />;
  const layout = request?.layout;
  if (!layout) return <Spin />;
  const choice = layout.choices.find(item => item.id === selected) ?? layout.choices[0];
  if (!choice) return <Empty />;
  return <section className="tr-replay-market">
    <SignalSelect choices={layout.choices} value={choice.id} onChange={setSelected} />
    <SignalPages key={JSON.stringify([jobURL(job), choice.id])} job={job} layout={layout} choice={choice} />
  </section>;
}

function SignalPages({ job, layout, choice }: { job: JobReference; layout: SignalLayout; choice: SignalChoice }): React.ReactElement {
  const { t } = useTranslation();
  const [page, setPage] = useState(1);
  const [data, setData] = useState<LedgerPage<SignalPoint>>();
  const [chart, setChart] = useState<PriceSignal>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(true);
  const [epoch, setEpoch] = useState(0);
  const session = useRef<{ pager: LedgerPager<SignalPoint>; abort: AbortController; busy: boolean } | null>(null);
  async function read(next: number): Promise<void> {
    const current = session.current;
    if (!current || current.busy) return;
    current.busy = true;
    setBusy(true);
    setError("");
    try {
      const result = await current.pager.get(next);
      if (!current.abort.signal.aborted) {
        setPage(next);
        setData(result);
        setChart({ label: choice.role, points: result.rows });
      }
    } catch (reason) {
      if (!current.abort.signal.aborted) setError(String((reason as Error).message || reason));
    } finally {
      current.busy = false;
      if (!current.abort.signal.aborted) setBusy(false);
    }
  }
  useEffect(() => {
    const abort = new AbortController();
    const pager = new LedgerPager(() => openReplaySignals(job, layout, choice, abort.signal), PAGE_SIZE);
    session.current = { pager, abort, busy: false };
    void read(1);
    return () => {
      abort.abort();
      session.current = null;
      void pager.close().catch(() => {});
    };
  }, [epoch]); // The parent keys the view by Job, strategy, role and product.
  return <>
    {error ? <Alert type="error" showIcon message={t("replaySignals.failed")} description={error}
      action={<Button size="small" onClick={() => setEpoch(value => value + 1)}>{t("retry")}</Button>} /> : null}
    {page > 1 || data?.hasMore ? <Space size={6} className="tr-replay-signal-pages">
      <Button size="small" disabled={busy || !!error || page <= 1} onClick={() => void read(page - 1)}>{t("pagination.previous")}</Button>
      <span>{t("pagination.page", { page })}</span>
      <Button size="small" disabled={busy || !!error || !data?.hasMore} onClick={() => void read(page + 1)}>{t("pagination.next")}</Button>
    </Space> : null}
    {chart?.points.length ? <Spin spinning={busy}><MarketChart bars={EMPTY_BARS} signal={chart}
      hasOI={false} zone="UTC" bands={EMPTY_BANDS} selectedBand="" onUnavailable={noop} /></Spin> :
      busy ? <Spin /> : <Empty description={t("replaySignals.emptyWindow")} />}
  </>;
}
