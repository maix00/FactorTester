import React, { useEffect, useId, useRef, useState } from "react";
import { Alert, Button, Checkbox, Empty, Input, Select, Space, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { MarketChart } from "../components/market-chart.tsx";
import { jobURL, type JobReference } from "../job-model.ts";
import type { PriceMarker, RangeBand } from "../charts/runtime.ts";
import { LedgerPager, type LedgerPage } from "./ledger-pages.ts";
import { loadReplayMarketSeries, openReplayBars, replayFillMarkers, type FrozenReplayBar, type ReplayMarketSeries } from "./replay-market.ts";
import { replayRestingPrices, type OrderPriceProjection } from "./replay-resting-prices.ts";
import { useReplaySignalOverlay } from "./replay-signal-view.tsx";
import "./replay-market.css";

const EMPTY_BANDS: RangeBand[] = [];
const noop = (): void => {};
const FILE_PAGE_SIZE = 640;

export function ReplayMarketView({ job, files, fills, resting, signals, expectedHash }: {
  job: JobReference; files: string[]; fills?: string; resting: boolean; signals: boolean; expectedHash?: string;
}): React.ReactElement {
  const { t } = useTranslation();
  const instrumentID = useId();
  const [series, setSeries] = useState<ReplayMarketSeries[] | null>(null);
  const [selected, setSelected] = useState("");
  const [showFills, setShowFills] = useState(false);
  const [showResting, setShowResting] = useState(false);
  const [signalChoice, setSignalChoice] = useState<string>();
  const [error, setError] = useState("");
  const [epoch, setEpoch] = useState(0);
  const fileKey = JSON.stringify(files);
  const jobKey = jobURL(job);
  useEffect(() => {
    const controller = new AbortController();
    setSeries(null);
    setError("");
    void loadReplayMarketSeries(job, files, controller.signal, expectedHash).then(data => {
      if (!controller.signal.aborted) setSeries(data);
    }).catch(reason => {
      if (!controller.signal.aborted) setError(String(reason.message || reason));
    });
    return () => controller.abort();
  }, [fileKey, jobKey, expectedHash, epoch]);
  if (error) return <Alert type="error" showIcon message={t("replayMarket.loadFailed")} description={error}
    action={<Button size="small" onClick={() => setEpoch(value => value + 1)}>{t("retry")}</Button>} />;
  if (!series) return <Spin />;
  const stream = series.find(item => item.artifact === selected) ?? series[0];
  if (!stream) return <Empty description={t("empty")} />;
  const source = [stream.bundle_id, stream.member_id, stream.source_manager_id, stream.source_node_id].filter(Boolean);
  return <section className="tr-replay-market">
    <div className="tr-replay-market-identity">
      <label htmlFor={instrumentID}>{t("executionLedger.instrument")}</label>
      <Select id={instrumentID} value={stream.artifact} onChange={setSelected}
        options={series.map(item => ({ value: item.artifact, label: item.instrument_id }))} />
      {source.length ? <span>{source.join(" · ")}</span> : null}
    </div>
    <ReplayMarketChart key={JSON.stringify([jobKey, stream.artifact, expectedHash])} job={job} stream={stream} fills={fills} resting={resting} showResting={showResting} setShowResting={setShowResting} signals={signals} marketHash={expectedHash}
      signalChoice={signalChoice} setSignalChoice={setSignalChoice} showFills={showFills} setShowFills={setShowFills} />
  </section>;
}

function ReplayMarketChart({ job, stream, fills, resting, showResting, setShowResting, signals, marketHash, signalChoice, setSignalChoice, showFills, setShowFills }: {
  job: JobReference; stream: ReplayMarketSeries; fills?: string; signals: boolean; marketHash?: string;
  resting: boolean; showResting: boolean; setShowResting: (value: boolean) => void;
  signalChoice?: string; setSignalChoice: (value?: string) => void;
  showFills: boolean; setShowFills: (value: boolean) => void;
}): React.ReactElement {
  const { t } = useTranslation();
  const [state, setState] = useState<(LedgerPage<FrozenReplayBar> & { page: number }) | null>(null);
  const [markers, setMarkers] = useState<PriceMarker[]>();
  const [markerError, setMarkerError] = useState("");
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [epoch, setEpoch] = useState(0);
  const reader = useRef<{ pager: LedgerPager<FrozenReplayBar>; signal: AbortSignal; busy: boolean } | null>(null);

  const read = async (page: number): Promise<void> => {
    const current = reader.current;
    if (!current || current.busy || page < 1) return;
    current.busy = true;
    setBusy(true);
    setError("");
    try {
      const next = await current.pager.get(page);
      if (!current.signal.aborted) setState({ ...next, page });
    } catch (reason) {
      if (!current.signal.aborted) setError(String((reason as Error).message || reason));
    } finally {
      current.busy = false;
      if (!current.signal.aborted) setBusy(false);
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    const pager = new LedgerPager(() => openReplayBars(job, stream, controller.signal), FILE_PAGE_SIZE);
    reader.current = { pager, signal: controller.signal, busy: false };
    void read(1);
    return () => {
      controller.abort();
      reader.current = null;
      void pager.close().catch(() => {});
    };
  }, [epoch]); // The parent key scopes the reader to a single frozen file.

  const bars = state?.rows;
  const [priceQuery, setPriceQuery] = useState("");
  const [priceResult, setPriceResult] = useState<{ key: string; value?: OrderPriceProjection; error?: string }>();
  const priceKey = resting && showResting && bars?.length ?
    JSON.stringify([jobURL(job), stream.instrument_id, bars[0].availableNs, bars[bars.length - 1].availableNs, priceQuery]) : "";
  const prices = priceKey && priceResult?.key === priceKey ? priceResult : undefined;
  useEffect(() => {
    if (!priceKey || !bars?.length) return;
    const controller = new AbortController();
    void replayRestingPrices(job, stream.instrument_id, bars, priceQuery, controller.signal).then(value => {
      if (!controller.signal.aborted) setPriceResult({ key: priceKey, value });
    }).catch(reason => {
      if (!controller.signal.aborted) setPriceResult({ key: priceKey, error: String(reason.message || reason) });
    });
    return () => controller.abort();
  }, [priceKey, bars, priceQuery, stream.instrument_id, job.job_id, job.server_id, job.service_port, job.execution_node_id]);
  const overlay = useReplaySignalOverlay(job, signals, marketHash, stream.instrument_id, signalChoice, setSignalChoice, bars);
  useEffect(() => {
    setMarkers(undefined);
    setMarkerError("");
    if (!showFills || !fills || !bars?.length) return;
    const controller = new AbortController();
    void replayFillMarkers(job, fills, stream, bars, controller.signal).then(rows => {
      if (!controller.signal.aborted) setMarkers(rows);
    }).catch(reason => {
      if (!controller.signal.aborted) setMarkerError(String(reason.message || reason));
    });
    return () => controller.abort();
  }, [bars, fills, showFills]);

  return <>
    {fills || resting || overlay.control || (state && (state.page > 1 || state.hasMore)) ? <div className="tr-replay-market-controls">
      {fills ? <Checkbox checked={showFills} onChange={event => setShowFills(event.target.checked)}>{t("replayMarket.showFills")}</Checkbox> : null}
      {resting ? <Checkbox checked={showResting} onChange={event => setShowResting(event.target.checked)}>{t("replayMarket.resting")}</Checkbox> : null}
      {overlay.control}
      {state && (state.page > 1 || state.hasMore) ? <Space size={6}>
        <Button size="small" disabled={busy || !!error || !state || state.page <= 1}
          onClick={() => state && void read(state.page - 1)}>{t("pagination.previous")}</Button>
        {state ? <span>{t("pagination.page", { page: state.page })}</span> : null}
        <Button size="small" disabled={busy || !!error || !state?.hasMore}
          onClick={() => state && void read(state.page + 1)}>{t("pagination.next")}</Button>
      </Space> : null}
    </div> : null}
    {priceKey ? <div className="tr-replay-price-filter">
      <Input.Search allowClear maxLength={160} aria-label={t("replayMarket.filterPrices")} placeholder={t("replayMarket.filterPrices")}
        onSearch={value => setPriceQuery(value.trim())} />
      {!prices ? <Spin size="small" /> : prices.error ? <Alert type="error" message={t("replayMarket.pricesFailed")} description={prices.error} /> :
        prices.value && prices.value.matches > prices.value.lines.length ? <span role="status">
          {t("replayMarket.priceLimit", { count: prices.value.matches, visible: prices.value.lines.length })}
        </span> : prices.value?.matches === 0 ? <span role="status">{t("replayMarket.noPrices")}</span> :
        prices.value ? <span className="tr-replay-price-legend">
          {prices.value.lines.some(row => row.side === "BUY") ? <span className="tr-replay-buy">{t("replayMarket.priceBuy")}</span> : null}
          {prices.value.lines.some(row => row.side === "SELL") ? <span className="tr-replay-sell">{t("replayMarket.priceSell")}</span> : null}
        </span> : null}
    </div> : null}
    {error || markerError ? <Alert type="error" showIcon message={t("replayMarket.loadFailed")} description={error || markerError}
      action={error ? <Button size="small" onClick={() => setEpoch(value => value + 1)}>{t("retry")}</Button> : undefined} /> : null}
    {bars?.length ? <div className="tr-replay-chart"><Spin spinning={busy}><MarketChart bars={bars} markers={showFills ? markers : undefined} signal={overlay.signal} restingPrices={prices?.value?.lines}
      hasOI={false} zone="UTC" bands={EMPTY_BANDS} selectedBand="" onUnavailable={noop} /></Spin></div> : busy ? <Spin /> : null}
    {showFills && fills && bars?.length ? <div className="tr-replay-market-legend" role="status">
      {markerError ? null : markers === undefined ? <Spin size="small" /> : markers.length ? <>
        <span className="tr-replay-buy">{t("replayMarket.buy")}</span>
        <span className="tr-replay-sell">{t("replayMarket.sell")}</span>
      </> : t("replayMarket.noFills")}
    </div> : null}
  </>;
}
