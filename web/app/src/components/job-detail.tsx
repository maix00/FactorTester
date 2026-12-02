import React, { useEffect, useRef, useState } from "react";
import { DownloadOutlined } from "@ant-design/icons";
import { Alert, Button, Empty, Progress, Select, Space, Spin, Tabs, Tag } from "antd";
import { useTranslation } from "react-i18next";
import { request } from "../configuration/api.ts";
import { partitionJobArtifacts, jobURL, jobDetailOf, progressPercent, terminalStatus, type JobReference } from "../job-model.ts";
import { useAuth } from "../auth.tsx";
import { JobCustomAnalysisResult } from "./job-custom-analysis-result.tsx";
import { JobCustomAnalyses } from "./job-custom-analyses.tsx";
import { ICJobResults } from "./ic-job-results.tsx";
import { retainedICProjections } from "../charts/ic-results.ts";
import { JobOutputCleanup } from "./job-output-cleanup.tsx";
import { JobOutputRequest } from "./job-output-request.tsx";
import { usePageInstance } from "../page-instance.ts";
import { readJobArtifact } from "../artifacts.ts";
import { FactorResults } from "./factor-results.tsx";
import { seriesArtifact } from "../charts/factor-result.ts";
import { useJobConfigurationRestore, type RestoreSource } from "../configuration/use-job-configuration-restore.ts";
import { FrozenJobExecution, FrozenRunSpec } from "./frozen-run-spec.tsx";
import { PropertyGroups } from "./property-groups.tsx";
import { ObjectReference } from "./object-reference.tsx";
import { ResultView } from "./result-view.tsx";
import { TRDataTable } from "./data-table.tsx";
import { JobHtmlReport } from "./job-html-report.tsx";
import { NautilusJobResults } from "./nautilus-job-results.tsx";
import { hasNautilusReportFiles } from "../job-results/nautilus-report.ts";
import { FactorTypeResults } from "../job-results/factor-type-view.tsx";
import { EquityCurveView } from "../job-results/equity-curve-view.tsx";
import { historicalBacktestOutputs } from "../job-results/historical-backtest.ts";
import { HistoricalBacktestTables } from "../job-results/historical-backtest-tables.tsx";

export function JobDetail({ job, readOnly = false }: { job: JobReference; readOnly?:boolean }): React.ReactElement {
  const { t } = useTranslation();
  const { session } = useAuth();
  const instance = usePageInstance();
  const [detail, setDetail] = useState<Record<string, any> | null>(null);
  const [progress, setProgress] = useState<Record<string, unknown> | null>(null);
  const [result, setResult] = useState<unknown>(null);
  const [artifactCatalog, setArtifactCatalog] = useState<{ items: Record<string, any>[]; serverId: string } | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const artifactRequest = useRef<AbortController | null>(null);
  const [activeTab, setActiveTab] = useState("overview");
  const [artifactPage, setArtifactPage] = useState(1);
  const [artifactPageSize, setArtifactPageSize] = useState(20);
  const [outputError, setOutputError] = useState("");
  const [downloadError, setDownloadError] = useState("");
  const [artifactName, setArtifactName] = useState("");
  const [approving, setApproving] = useState(false);
  const [approvalError, setApprovalError] = useState("");
  const approvalRequest = useRef<AbortController | null>(null);
  const approve = async (): Promise<void> => {
    if (approvalRequest.current) return;
    const controller = new AbortController();
    approvalRequest.current = controller;
    setApproving(true);
    setApprovalError("");
    try {
      await request(jobURL(job, "/approve"), { method: "POST", signal: controller.signal });
      if (!controller.signal.aborted) setRefresh(value => value + 1);
    } catch (reason) {
      if (!controller.signal.aborted) setApprovalError(String((reason as Error).message));
    } finally {
      if (approvalRequest.current === controller) {
        approvalRequest.current = null;
        setApproving(false);
      }
    }
  };
  useEffect(() => () => artifactRequest.current?.abort(), []);
  const downloadArtifact = async (name: string): Promise<void> => {
    setDownloadError("");
    artifactRequest.current?.abort(); const controller = new AbortController(); artifactRequest.current = controller;
    try {
      const blob = await readJobArtifact(job, name, controller.signal); if (controller.signal.aborted) return;
      const url = URL.createObjectURL(blob), link = document.createElement("a");
      link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (reason) { if (!controller.signal.aborted) setDownloadError(String((reason as Error).message)); }
  };
  useEffect(() => {
    if (instance.active === false || !job.job_id) return;
    const controller = new AbortController(); let stream: EventSource | undefined; let fallback: ReturnType<typeof setTimeout> | undefined;
    artifactRequest.current?.abort(); setArtifactName("");
    setApproving(false); setApprovalError("");
    setDetail(null); setError(""); setOutputError(""); setDownloadError(""); setArtifactPage(1); setResult(null); setArtifactCatalog(null); setProgress(null);
    const loadOutputs = async (status: string): Promise<void> => {
      const options = { signal: controller.signal };
      const [artifacts, result] = await Promise.allSettled([
        request(jobURL(job, "/artifacts"), options),
        status === "succeeded" ? request(jobURL(job, "/result"), options) : Promise.resolve(null),
      ]);
      if (controller.signal.aborted) return;
      if (result.status === "fulfilled" && result.value) setResult(result.value.result ?? result.value);
      if (artifacts.status === "fulfilled") {
        const value = artifacts.value;
        const items = value.artifacts ?? value.items;
        if (Array.isArray(items)) setArtifactCatalog({
          items, serverId: typeof value.storage_server_id === "string" ? value.storage_server_id : "",
        });
      }
      const failures = [artifacts, result].filter((value): value is PromiseRejectedResult => value.status === "rejected");
      setOutputError(failures.map(value => String(value.reason?.message || value.reason)).join(" · "));
    };
    const load = async (): Promise<boolean> => {
      const data = jobDetailOf(await request(jobURL(job), { signal: controller.signal }));
      if (controller.signal.aborted) return true;
      setDetail(data); setProgress(data.progress || null);
      if (terminalStatus(data.status)) { stream?.close(); await loadOutputs(data.status); }
      return terminalStatus(data.status);
    };
    void load().then((done) => {
      if (controller.signal.aborted || done) return;
      stream = new EventSource(jobURL(job, "/stream"), { withCredentials: true });
      const update = (event: MessageEvent): void => {
        if (controller.signal.aborted) return;
        try {
          const data = JSON.parse(event.data);
          if (data.latest_progress) setProgress(data.latest_progress);
          else if (data.percent !== undefined || data.completed !== undefined) setProgress(data);
          if (data.status) setDetail((old) => ({ ...old, status: data.status }));
          if (terminalStatus(data.status)) { stream?.close(); void load().catch((reason) => { if (!controller.signal.aborted) setError(String(reason.message || reason)); }); }
        } catch { /* a malformed transport frame is not a result */ }
      };
      stream.addEventListener("progress", update as EventListener);
      stream.addEventListener("heartbeat", update as EventListener);
      stream.addEventListener("result", update as EventListener);
      stream.onerror = () => {
        stream?.close();
        const poll = (): void => { void load().then((done) => { if (!controller.signal.aborted && !done) fallback = setTimeout(poll, 3000); }).catch((reason) => { if (!controller.signal.aborted) setError(reason.message); }); };
        fallback = setTimeout(poll, 3000);
      };
    }).catch((reason: Error) => { if (!controller.signal.aborted) setError(reason.message); });
    return () => {
      controller.abort(); stream?.close(); clearTimeout(fallback);
      approvalRequest.current?.abort(); approvalRequest.current = null;
    };
  }, [job.job_id, job.server_id, job.service_port, job.execution_node_id, refresh, instance.active]);
  if (!job.job_id) return <Empty description={t("empty")} />;
  if (error) return <Alert type="error" showIcon message={error} action={<Button onClick={() => setRefresh((value) => value + 1)}>{t("retry")}</Button>} />;
  if (!detail) return <Spin />;
  const awaitingApproval = detail.status === "awaiting_confirmation";
  const confirmationMessages = awaitingApproval && Array.isArray(detail.plan_notices)
    ? detail.plan_notices.filter(notice => notice?.severity === "confirmation_required" && typeof notice.message === "string")
      .map(notice => notice.message)
    : [];
  const terminal = terminalStatus(detail.status);
  const percent = terminal ? undefined : progressPercent(progress, detail.status);
  const kind = typeof detail.kind === "string" && detail.kind
    ? t(`configuration.analysisNames.${detail.kind}`, { defaultValue: detail.kind }) : t("jobs.detail");
  const title = detail.task_name || job.task_name || kind;
  const artifacts = artifactCatalog?.items ?? detail.artifacts ?? [];
  const retained = partitionJobArtifacts(artifacts, detail.input_artifacts || []);
  const outputNames = retained.outputs.map(item => String(item.name));
  const history = detail.kind === "backtest" ? historicalBacktestOutputs(outputNames) : undefined;
  const retainedFactorSeries = seriesArtifact(artifacts);
  const icProjections = ["ic", "ic_test"].includes(detail.kind)
    ? retainedICProjections(detail.output_declarations, outputNames) : [];
  const customResultName = detail.supplemental_kind === "custom_python_analysis"
    ? outputNames.find(name => name.startsWith("custom-analysis-result--")) : undefined;
  const htmlOptions = retained.outputs.filter(item => /\.html?$/i.test(item.name || ""))
    .map(item => ({ label: item.name, value: item.name }));
  const canViewSupplementals = !readOnly && !!session?.username && !session.visitor_login &&
    terminalStatus(detail.status) && detail.job_role !== "supplemental" && !detail.local_run;
  const canGenerateOutputs = detail.status === "succeeded" && ["ic", "ic_test"].includes(detail.kind) &&
    (retained.outputs.some(item => item.name === "result") || Boolean(detail.result_summary));

  const cleanupServer = !readOnly && instance.active !== false && terminal && !detail.local_run &&
    !!session?.username && !session.visitor_login && session.username === detail.owner &&
    artifactCatalog?.serverId && retained.outputs.length ? artifactCatalog.serverId : "";
  const artifactTable = (rows: Record<string, any>[], remove?: (name: string) => React.ReactNode): React.ReactElement => <div className="tr-job-file-table"><TRDataTable rows={rows} rowKey="name" columns={[
    { title: t("jobs.artifactName"), dataIndex: "name", render: (name: string) => <span className="tr-job-file-name">{name}</span> },
    { title: t("jobs.action"), key: "download", align: "right", width: remove ? 104 : 88, render: (_, item) => <Space size={4}><Button type="text"
      size="small" icon={<DownloadOutlined />} title={t("jobs.download")} aria-label={`${t("jobs.download")} · ${item.name}`}
      onClick={() => void downloadArtifact(String(item.name))} />{remove?.(String(item.name))}</Space> },
  ]} pagination={{ page: artifactPage, pageSize: artifactPageSize, total: rows.length, hideOnSinglePage: true, onChange: (page, size) => { setArtifactPage(page); setArtifactPageSize(size); } }} /></div>;
  return <div className="tr-job-page-detail">
    <header className="tr-job-state">
      <div className="tr-job-identity">
        <h2>{title}</h2>
        <span className="tr-job-id">{detail.job_id || job.job_id}</span>
      </div>
      <div className="tr-job-actions">
        <Tag className="tr-job-status" color={detail.status === "succeeded" ? "green" : detail.status === "failed" ? "red" : "blue"}>{t(`jobs.states.${detail.status}`, { defaultValue: detail.status })}</Tag>
        {!readOnly && awaitingApproval ? <Button type="primary" loading={approving} onClick={() => void approve()}>{t("jobs.approve")}</Button> : null}
        {!readOnly && !terminal ? <Button danger disabled={approving} onClick={() => { void request(jobURL(job, "/cancel"), { method: "POST" }).then(() => setRefresh((value) => value + 1)).catch((reason) => setError(reason.message)); }}>{t("jobs.cancel")}</Button> : null}
      </div>
      {percent !== undefined || progress?.phase || progress?.message ? <div className="tr-job-progress">
        {percent !== undefined ? <Progress percent={percent} showInfo status="active" /> : null}
        {progress?.phase || progress?.message ? <span className="tr-job-phase">{String(progress.phase || progress.message)}</span> : null}
      </div> : null}
    </header>
    {confirmationMessages.length ? <Alert type="warning" showIcon message={confirmationMessages.join(" · ")} /> : null}
    {awaitingApproval && approvalError ? <Alert type="error" showIcon message={approvalError} /> : null}
    {detail.error ? <Alert type="error" showIcon message={typeof detail.error === "string" ? detail.error : detail.error.message || JSON.stringify(detail.error)} /> : null}
    {outputError || downloadError ? <Alert type="error" showIcon message={[outputError, downloadError].filter(Boolean).join(" · ")} action={<Button onClick={() => setRefresh(value => value + 1)}>{t("retry")}</Button>} /> : null}
    <Tabs className="tr-job-tabs" activeKey={activeTab} destroyOnHidden onChange={(key) => { setActiveTab(key); setArtifactPage(1); }} items={[
      { key: "overview", label: t("jobs.overview"), children: <><PropertyGroups groups={[{key:"job",title:t("jobs.overview"),items:[
        {key:"kind",label:t("configuration.testKind"),value:detail.kind,render:value => t(`configuration.analysisNames.${value}`,{defaultValue:String(value)})},
        {key:"status",label:t("jobs.status"),value:detail.status,render:value => t(`jobs.states.${value}`,{defaultValue:String(value)})},
        {key:"server",label:t("jobs.server"),value:detail.server_name || detail.server_id || job.server_id},
        {key:"port",label:t("jobs.port"),value:detail.port ?? detail.service_port ?? job.service_port},
        {key:"owner",label:t("library.owner"),value:detail.owner_username || detail.owner_ref,render:value=><ObjectReference value={{kind:"user",ref:String(value),label:detail.owner_alias || String(value)}} />},
        {key:"profile",label:t("research.profile"),value:detail.profile_id || detail.profile_ref || detail.profile_key,render:value=><ObjectReference value={{kind:"profile",ref:String(value),profileKey:detail.profile_key,owner:detail.owner_username || detail.owner_ref}} />},
      ]}]} />{detail.result_summary ? <ResultView value={detail.result_summary} /> : null}</> },
      { key: "results", label: t("jobs.results"), children: customResultName
        ? <JobCustomAnalysisResult job={job} name={customResultName} />
        : icProjections.length ? <ICJobResults key={jobURL(job)} job={job} projections={icProjections} names={outputNames} />
        : detail.kind === "backtest" && hasNautilusReportFiles(outputNames, result ?? detail.result_summary) ? <NautilusJobResults
        job={job} result={result ?? detail.result_summary} files={outputNames} download={name => void downloadArtifact(name)}
      /> : history && (history.equity || history.returns || history.tables.length) ? <Tabs className="tr-nautilus-tabs" destroyOnHidden items={[
        ...(history.equity ? [{ key: "equity", label: t("historicalEquity.title"),
          children: <EquityCurveView key={jobURL(job)} job={job} artifact={history.equity} /> }] : []),
        ...(history.returns ? [{ key: "returns", label: t("historicalEquity.returns"),
          children: <EquityCurveView key={jobURL(job)} job={job} artifact={history.returns} returns /> }] : []),
        ...(history.tables.length ? [{ key: "details", label: t("historicalEquity.details"),
          children: <HistoricalBacktestTables key={jobURL(job)} job={job} options={history.tables.map(({ key, artifact }) => ({
            value: artifact, label: t(`historicalEquity.tables.${key}`),
          }))} /> }] : []),
        { key: "summary", label: t("jobs.overview"), children: <ResultView value={result ?? detail.result_summary} /> },
        ...(retainedFactorSeries ? [{ key: "factor-series", label: t("factorResults.title"),
          children: <FactorResults result={null} artifactName={retainedFactorSeries} job={job} /> }] : []),
      ]} /> : detail.kind === "factor_type_analysis" && (result ?? detail.result_summary) ? <FactorTypeResults key={jobURL(job)} value={result ?? detail.result_summary} /> : detail.kind === "factor_evaluation" ? <FactorResults result={result || detail.result_summary} artifactName={seriesArtifact(artifacts, true)} job={job} marketOverlay={{configuration: detail.configuration || detail.run_spec || detail.job_spec}} /> : seriesArtifact(artifacts) ? <Tabs items={[
        { key: "summary", label: t("jobs.overview"), children: <ResultView value={result} /> },
        { key: "factor-series", label: t("factorResults.title"), children: <FactorResults result={null} artifactName={seriesArtifact(artifacts)} job={job} /> },
      ]} /> : result ? <ResultView value={result} /> : <Empty description={t(terminalStatus(detail.status) ? "empty" : "jobs.waitingResults")} /> },
      { key: "configuration", label: t("jobs.configuration"), children: <>
        {!readOnly ? <RestoreJobConfiguration source={{ ...detail, job_id: job.job_id, server_id: job.server_id || detail.server_id }} /> : null}
        <FrozenJobExecution plan={detail.execution_plan} binding={detail.job_spec?.execution_binding} />
        <FrozenRunSpec hash={detail.run_spec_hash} serverID={job.server_id || detail.server_id} />
      </> },
      { key: "inputs", label: t("jobs.inputs"), children: artifactTable(retained.inputs) },
      ...(canViewSupplementals ? [{ key: "custom-analyses", label: t("customAnalysis.title"),
        children: <JobCustomAnalyses key={jobURL(job)} job={job} />,
      }] : []),
      { key: "outputs", label: t("jobs.output"), children: <>
        {canViewSupplementals ? <JobOutputRequest key={jobURL(job)} job={job} canGenerate={canGenerateOutputs} /> : null}
        {cleanupServer ? <JobOutputCleanup key={JSON.stringify([cleanupServer, job.job_id])}
          serverId={cleanupServer} jobId={job.job_id} refresh={() => setRefresh(value => value + 1)}>
          {remove => artifactTable(retained.outputs, remove)}
        </JobOutputCleanup> : artifactTable(retained.outputs)}
        {htmlOptions.length ? <Select aria-label={t("jobs.preview")} placeholder={t("jobs.preview")} style={{ width: "100%", marginTop: 16 }}
          value={artifactName || undefined} options={htmlOptions} onChange={setArtifactName} /> : null}
        {artifactName ? <JobHtmlReport job={job} name={artifactName} /> : null}</> },
    ]} /></div>;
}

function RestoreJobConfiguration({ source }: { source: RestoreSource }): React.ReactElement | null {
  const { t } = useTranslation();
  const { canRestore, restore, restoring } = useJobConfigurationRestore();
  if (!canRestore(source)) return null;
  return <div className="tr-job-configuration-actions">
    <Button loading={restoring === source.job_id} onClick={() => void restore(source)}>{t("jobs.restoreConfiguration")}</Button>
  </div>;
}
