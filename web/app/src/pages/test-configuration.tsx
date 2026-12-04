import {appEntrySearch} from "../app-route.ts";
import React, { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { OutputChoices } from "../components/output-choices.tsx";
import { Alert, Button, Checkbox, Empty, Input, Modal, Pagination, Select, Switch, Tabs } from "antd";
import Form from "@rjsf/antd";
import validator from "../configuration/validator.ts";
import type { RJSFSchema } from "@rjsf/utils";
import { useTranslation } from "react-i18next";
import { notify } from "../notifications/core.ts";
import { usePageInstance } from "../page-instance.ts";
import { WorkspaceJobHistory } from "../configuration/workspace-job-history.tsx";
import type { JobReference } from "../job-model.ts";
import { ConfigurationTemplates } from "../configuration/templates.tsx";
import { TestInputs } from "../configuration/test-inputs.tsx";
import { VenueEditor, type VenueEditorContract } from "../configuration/venue-editor.tsx";
import { ExecutionTargetPicker } from "../configuration/execution-target.tsx";
import { configurationDraft, replaceConfiguration, planFromConfiguration, planSchema, executionChoiceFromDocument, resolutionInputKey, applyResolution, hasUnsavedAuthoringChanges, type ExecutionChoice, type OutputChoice } from "../configuration/plan-document.ts";
import { runRequest } from "../configuration/run.ts";
import { request } from "../configuration/api.ts";
import { PlusOutlined, ReloadOutlined, ArrowLeftOutlined, CodeOutlined, CalendarOutlined, BarChartOutlined, DatabaseOutlined, FileTextOutlined, FolderOpenOutlined, RightOutlined } from "@ant-design/icons";
import { settingsSection } from "../configuration/settings-navigation.ts";
import { useCompactLayout } from "../configuration/layout.ts";
import { useConfigurationNavigation, type ConfigurationView } from "../configuration/navigation.ts";
import { seedStrategyTestPlan } from "../configuration/strategy-test-entry.ts";
import { configurationStrategies, readStrategyTemplate, type StrategyChoice } from "../configuration/strategies.ts";
import { seedFactorTestPlan } from "../configuration/factor-test-entry.ts";
import { NO_DEFAULTS } from "../configuration/form-options.ts";
import { useStrategyEditor } from "../configuration/strategy-editor.tsx";
import { CodeView } from "../configuration/code-view.tsx";
import { acknowledgeSave, createDraft, fieldSchema, parseDraft, readPath, writePath,
         type Draft, type JSONObject, type Path } from "../configuration/draft.ts";
import {useAssistedPlan} from "../configuration/use-assisted-plan.ts";
import "../configuration/editor.css";

interface Workspace { workspace_id: string; title: string }
interface Field { group_title?: string; scope_policy?: string; path: Path; key: string; analysis: string; group: string; title: string; description: string; value: unknown }
interface Contract { analysis_options?:Record<string,{input_editor?:string;requires_products?:boolean;root_inputs?:boolean}>; venue_editor?: VenueEditorContract; outputs?: OutputChoice[]; input_schemas?: Record<string, JSONObject>; input_defaults?: Record<string, JSONObject>; schema: JSONObject; catalog: Field[] }
interface Configuration { payload: JSONObject; execution_plan?: JSONObject; revision: number }


export function TestConfigurationPage({ embedded = false }: { embedded?: boolean }): React.ReactElement {
  const { t, i18n } = useTranslation();
  const instance = usePageInstance();
  const [planDraft,setPlanDraft]=useState<Draft|null>(null);
  const draft=useMemo(()=>configurationDraft(planDraft),[planDraft]);
  const planValue=useMemo(()=>parseDraft(planDraft?.text||"{}"),[planDraft?.text]);
  const executionChoice=executionChoiceFromDocument(planValue.value);
  const [resolutionEpoch,setResolutionEpoch]=useState(0);
  const [resolving,setResolving]=useState(false),[resolutionError,setResolutionError]=useState("");
  const setDraft=useCallback((update:React.SetStateAction<Draft|null>)=>setPlanDraft(current=>{
    const view=configurationDraft(current);const next=typeof update==="function"?update(view):update;
    if(!next)return null;
    return current?replaceConfiguration(current,next):createDraft(planFromConfiguration(parseDraft(next.text).value||{}),next.revision);
  }),[]);
  const changeExecution=useCallback((value:ExecutionChoice)=>setPlanDraft(current=>current?{...current,text:writePath(current.text,["execution"],value),source:"form"}:current),[]);
  const [availableTypes,setAvailableTypes]=useState<string[]>([]);
  const changeCapabilities=useCallback((types:string[])=>setAvailableTypes(types),[]);
  const analysis=String(readPath(planValue.value,["run_spec","analyses","0"])||"backtest");
  const setAnalysis = (value: string): void => setPlanDraft(current => {
    if (!current) return current;
    const text = writePath(current.text, ["run_spec", "analyses"], [value]);
    let next=writePath(text, ["run_spec", "output_requests"], []);
    if(contract?.analysis_options?.[value]?.requires_products===false)next=writePath(next,["execution","bundles"],[]);
    return {...current, text:next, source:"form"};
  });
  const [tab, setTab] = useState("execution");
  const [submission, setSubmission] = useState<{ workspace: string; manager: string; jobs: JobReference[] } | null>(null);
  const [seedTest,setSeedTest]=useState<({
    kind: "factor"; ref: string;
  } | { kind: "strategy"; template: StrategyChoice }) & { workspaceId: string } | null>(null);
  const [loadedWorkspaceId,setLoadedWorkspaceId]=useState("");
  const [workspace, setWorkspace] = useState(() => instance.args.workspaceId || (instance.mobile && instance.active !== false ? history.state?.trWorkspaceID || "" : "") || (instance.id === "standalone" ? new URLSearchParams(appEntrySearch()).get("workspace_id") || "" : ""));
  const [contract, setContract] = useState<Contract | null>(null);
  const analysisOptions=contract?.analysis_options?.[analysis];
  const usesStrategyInputs=analysisOptions?.input_editor === "strategies" || analysis === "backtest";
  const requiresProducts=analysisOptions?.requires_products !== false;
  const executionSelection=!!executionChoice.manager_id && (!requiresProducts || executionChoice.bundles.length>0);
  const outputChoices = (contract?.outputs ?? []).filter(item => item.before_run && item.analyses.includes(analysis));
  const documentSchema = useMemo(() => contract ? planSchema(contract.schema, contract.outputs ?? []) : null, [contract]);
  useAssistedPlan(instance.id,instance.active !== false,workspace,planDraft,documentSchema,setPlanDraft);
  const selectedOutputs = readPath(planValue.value, ["run_spec", "output_requests"]);
  const changeOutputs = (value: string[]): void => setPlanDraft(current => current ? {
    ...current, text: writePath(current.text, ["run_spec", "output_requests"], value), source: "form",
  } : current);
  const mobile = useCompactLayout();
  const { view, navigate, back } = useConfigurationNavigation();
  const lastFormView = useRef<ConfigurationView>({ page: "overview" });
  if (!["json", "preview"].includes(view.page)) lastFormView.current = view;
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [running, setRunning] = useState(false);
  const savingOperation = useRef(false), runningOperation = useRef(false);
  const [schemaError, setSchemaError] = useState(""), [workspaceError, setWorkspaceError] = useState("");
  const [schemaRevision, setSchemaRevision] = useState(0);
  const [conflict, setConflict] = useState(false);
  const [discard, setDiscard] = useState<{ workspace?: string; reload?: boolean; factorTest?: boolean } | null>(null);
  const [reload, setReload] = useState(0);
  const activeWorkspace = useRef(workspace);
  activeWorkspace.current = workspace;
  useEffect(() => {
    if (!instance.mobile || instance.active === false) return;
    history.replaceState({...history.state, trWorkspaceID: workspace}, "", "/app");
  }, [workspace, instance.mobile, instance.active]);
  const resolutionKey=useMemo(()=>resolutionInputKey(planValue.value),[planValue]);
  useEffect(()=>{
    if(!workspace||!executionChoice.manager_id||(requiresProducts && !executionChoice.bundles.length)||!resolutionKey){setResolutionError("");setResolving(false);return;}
    const controller=new AbortController();setResolutionError("");setResolving(true);
    setPlanDraft(current=>applyResolution(current,resolutionKey));
    const timer=setTimeout(()=>{
      request("/api/test-authoring/execution-plan/resolve",{method:"POST",signal:controller.signal,body:JSON.stringify({workspace_id:workspace,execution_plan:JSON.parse(resolutionKey)})}).then(result=>{
        if(controller.signal.aborted)return;
        setResolutionError("");setPlanDraft(current=>applyResolution(current,resolutionKey,result));
      }).catch(reason=>{if(!controller.signal.aborted)setResolutionError(reason.message);}).finally(()=>{if(!controller.signal.aborted)setResolving(false);});
    },400);
    return()=>{clearTimeout(timer);controller.abort();};
  },[workspace,resolutionKey,resolutionEpoch,requiresProducts]);
  const parsed = useMemo(() => parseDraft(draft?.text ?? "{}"), [draft?.text]);
  const deferredText = useDeferredValue(planDraft?.text);
  const validationErrors = useMemo(() => {
    if (!deferredText || !documentSchema) return [];
    const result = parseDraft(deferredText);
    return result.value ? validator.validateFormData(result.value, documentSchema as RJSFSchema).errors : [];
  }, [deferredText, documentSchema]);
  const dirty = !!planDraft && planDraft.text !== planDraft.savedText;

  useEffect(() => {
    const controller = new AbortController();
    setSchemaError("");
    request(`/api/test-authoring/configuration-schema?locale=${encodeURIComponent(i18n.language)}`, { signal: controller.signal })
      .then(value => { if (!controller.signal.aborted) setContract(value); }).catch((reason: Error) => { if (!controller.signal.aborted) setSchemaError(reason.message); });
    return () => controller.abort();
  }, [i18n.language, schemaRevision]);

  useEffect(() => {
    if (!workspace) { setDraft(null); setWorkspaceError(""); setLoadedWorkspaceId(""); return; }
    const controller = new AbortController();
    setLoading(true); setWorkspaceError(""); setConflict(false); setDraft(null); setLoadedWorkspaceId("");
    request(`/api/test-authoring/workspaces/${encodeURIComponent(workspace)}/configuration`, { signal: controller.signal })
      .then((value: { configuration: Configuration }) => {
        if (!controller.signal.aborted) { setPlanDraft(createDraft(value.configuration.execution_plan || planFromConfiguration(value.configuration.payload), value.configuration.revision)); setLoadedWorkspaceId(workspace); }
      })
      .catch((reason: Error) => { if (!controller.signal.aborted) setWorkspaceError(reason.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [workspace, reload]);

  useEffect(() => {
    if (!seedTest || seedTest.workspaceId !== workspace || loadedWorkspaceId !== workspace || loading || !contract || !planDraft) return;
    const seeded = seedTest.kind === "factor"
      ? seedFactorTestPlan(planDraft.text, seedTest.ref, contract.input_defaults?.ic || {})
      : seedStrategyTestPlan(planDraft.text, seedTest.template);
    setSeedTest(null);
    if (!seeded) {
      notify({ code: "configuration.seed-failed", type: "error", message: t(seedTest.kind === "factor" ? "configuration.factorTestSeedFailed" : "configuration.strategyTestSeedFailed") });
      return;
    }
    setPlanDraft(current => current ? {...current, text: seeded, source: "form"} : current);
    if (seedTest.kind === "strategy") {
      setTab("execution");
      navigate({ page: "strategy", id: "tr-strategy-binding:TR-01" });
    } else {
      setTab("configuration");
      navigate({ page: "overview" });
    }
  }, [seedTest, workspace, loadedWorkspaceId, loading, contract, planDraft, t, navigate]);

  useEffect(() => {
    if (!dirty) return;
    const prevent = (event: BeforeUnloadEvent): void => { event.preventDefault(); event.returnValue = ""; };
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, [dirty]);

  const catalog = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (contract?.catalog ?? []).filter((field) => (field.key !== "venues" || !contract?.venue_editor) && field.scope_policy !== "group_only" && (!executionSelection || !["data_source", "data_source_ref", "freq", "frequency"].includes(field.key)) && (!needle || `${field.title} ${field.key} ${field.description}`.toLowerCase().includes(needle)));
  }, [contract, query]);

  const change = (text: string): void => setDraft((current) => current ? { ...current, text, source: "json" } : current);
  const edit = (path: Path, value: unknown): void => {
    if (!draft) return;
    try {
      const text = writePath(draft.text, path, value);
      setDraft((current) => current ? { ...current, text, source: "form" } : current);
    } catch (reason) { notify({code:"configuration.edit.failed",type:"error",message:t("configuration.editFailed"),description:reason instanceof Error ? reason.message : String(reason)}); }
  };
  const creating=useRef(false);
  const createdWorkspace = useRef("");
  const create = async (seed?: "factor" | "strategy"): Promise<void> => {
    if(creating.current)return;
    creating.current=true;setLoading(true);
    try {
      let frozenFactor:Record<string,any>|undefined;
      if(seed === "factor"){
        const ref=String(instance.args.factorRef||"");
        if(!ref)throw new Error(t("configuration.factorTestMissing"));
        const query=new URLSearchParams({factor_ref:ref});
        if(instance.args.catalogOwner)query.set("owner_username",instance.args.catalogOwner);
        const selected=await request(`/api/factor-library/factors/detail?${query.toString()}`);
        frozenFactor=selected.factor;
        if(!frozenFactor||String(frozenFactor.ref||frozenFactor.factor_ref||"")!==ref||!frozenFactor.identity)throw new Error(t("configuration.factorTestMissing"));
      }
      const strategyEntry = seed === "strategy" ? instance.args.strategyTest : undefined;
      const template = strategyEntry
        ? await readStrategyTemplate(strategyEntry.templateRef, strategyEntry.revisionRef)
        : undefined;
      const entryLabel = frozenFactor ? frozenFactor.alias || instance.args.factorAlias : strategyEntry?.label;
      const value = await request("/api/test-authoring/workspaces", { method: "POST",
        body: JSON.stringify({ title: entryLabel ? `${t("configuration.newTitle")} · ${String(entryLabel)}` : t("configuration.newTitle"), factors: frozenFactor?[frozenFactor]:[] }) });
      const row = value.workspace as Workspace;
      createdWorkspace.current = row.workspace_id;
      if (frozenFactor) setSeedTest({ kind: "factor", workspaceId: row.workspace_id, ref: String(frozenFactor.ref || frozenFactor.factor_ref) });
      if (template) setSeedTest({ kind: "strategy", workspaceId: row.workspace_id, template });
      setWorkspace(row.workspace_id);
    } catch (reason) { notify({ code: "configuration.create.failed", type: "error", message: t("configuration.createFailed"), description: reason instanceof Error ? reason.message : String(reason) }); }
    finally { creating.current=false;setLoading(false); }
  };
  const save = async (): Promise<void> => {
    if (!draft || !documentSchema || !parsed.value || savingOperation.current || strategy.busy || strategy.invalid) return;
    const errors = validator.validateFormData(planValue.value, documentSchema as RJSFSchema).errors;
    if (errors.length) { notify({code:"configuration.validation",type:"error",message:t("configuration.fixErrors")}); return; }
    const submitted = planDraft!.text;
    const savingWorkspace = workspace;
    savingOperation.current = true; setSaving(true);
    try {
      const result = await request(`/api/test-authoring/workspaces/${encodeURIComponent(workspace)}/configuration`, {
        method: "PUT", body: JSON.stringify({ expected_revision: draft.revision, execution_plan: planValue.value }),
      }) as { configuration: Configuration };
      if (activeWorkspace.current !== savingWorkspace) return;
      setPlanDraft((current) => current ? acknowledgeSave(current, submitted, result.configuration.execution_plan || planFromConfiguration(result.configuration.payload), result.configuration.revision) : current);
      setConflict(false);
      notify({ code: "configuration.saved", type: "success", message: t("configuration.saved") });
    } catch (reason) {
      if (activeWorkspace.current !== savingWorkspace) return;
      if ((reason as { status?: number }).status === 409) setConflict(true);
      else notify({ code: "configuration.save.failed", type: "error", message: t("configuration.saveFailed"), description: reason instanceof Error ? reason.message : String(reason) });
    } finally { savingOperation.current = false; setSaving(false); }
  };

  const execute=async():Promise<void>=>{
    if(!draft||!planDraft||dirty||resolving||resolutionError||!executionChoice.resolved||runningOperation.current||strategy.busy||strategy.invalid)return;
    const currentWorkspace=workspace;runningOperation.current=true;setRunning(true);
    try{
      const value=await request(`/api/runs?server_id=${encodeURIComponent(executionChoice.manager_id)}`,{method:"POST",body:JSON.stringify({...runRequest(workspace,draft,analysis),expected_execution_binding_ref:executionChoice.resolved_ref})});
      if(activeWorkspace.current!==currentWorkspace)return;
      setSubmission({ workspace: currentWorkspace, manager: executionChoice.manager_id, jobs: value.jobs || [] });
      setTab("results");
      notify({code:"configuration.submitted",type:"success",message:t("configuration.submitted"),description:String(value.run_id||"")});
    }catch(reason){if(activeWorkspace.current===currentWorkspace){
      notify({code:"configuration.run.failed",type:"error",message:t("configuration.runFailed"),description:reason instanceof Error?reason.message:String(reason)});
      if((reason as {code?:string}).code==='execution_binding_changed')setResolutionEpoch(value=>value+1);
    }}
    finally{runningOperation.current=false;setRunning(false);}
  };

  const strategy = useStrategyEditor({ analysis, scope: `${workspace}:${reload}:${analysis}`, text: draft?.text || "{}", view, navigate: (next) => {
      if (view.page === "json" && next.page === "strategy") {
        const found = configurationStrategies(draft?.text || "{}").find(({ binding }) => binding.binding_id === next.id);
        if (found) { navigate({ page: "json", path: [...found.path, String(found.index)] }); return; }
      }
      navigate(next);
    },
    onChange: (text) => setDraft((current) => current ? { ...current, text, source: "form" } : current) });
  const selection = view.path;
  const allFields = (contract?.catalog ?? []).filter((field) => field.analysis === analysis && (field.key !== "venues" || !contract?.venue_editor) && field.scope_policy !== "group_only" && (!executionSelection || !["data_source", "data_source_ref", "freq", "frequency"].includes(field.key)) && (analysis !== "backtest" || !strategy.parameterKeys.has(field.key)));
  const runtimeCatalog = catalog.filter((field) => field.analysis === analysis && (analysis !== "backtest" || !strategy.parameterKeys.has(field.key)));
  const order = ["data", "execution", "funds", "other"];
  const groups = [...new Map(runtimeCatalog.map((field) => [`${field.analysis}:${settingsSection(field.group)}`, field])).entries()].sort((a, b) => order.indexOf(settingsSection(a[1].group)) - order.indexOf(settingsSection(b[1].group)));
  const selectedField = selection ? allFields.find((field) => field.path.join(".") === selection.join(".")) : undefined;
  const groupID = selectedField ? `${selectedField.analysis}:${settingsSection(selectedField.group)}` : view.id;
  const groupFields = (view.page === "field" && mobile && selectedField) ? [selectedField] : allFields.filter((field) => `${field.analysis}:${settingsSection(field.group)}` === groupID);
  const groupLabel = (field: Field): string => t(`configuration.sections.${settingsSection(field.group)}`);
  const groupName = groups.find(([id]) => id === groupID)?.[1];
  const registeredTypes = (readPath(contract?.schema, ["properties", "analyses", "properties"]) as JSONObject) || {};
  const supportedTypes = availableTypes.filter(key => key in registeredTypes);
  const supportedAnalysis = supportedTypes.includes(analysis);
  const testTypeOptions = supportedTypes.map(key => ({ value: key, label: t(`configuration.analysisNames.${key}`, { defaultValue: String((registeredTypes[key] as JSONObject)?.title || key) }) }));
  if (planDraft && !supportedAnalysis) testTypeOptions.unshift({ value: analysis, label: t(`configuration.analysisNames.${analysis}`, { defaultValue: analysis }) });
  const detail = view.page !== "overview";
  const panelTitle = view.page === "venues" ? t("venueEditor.title") : view.page === "json" ? t("configuration.json") : view.page === "outputs" ? t("configuration.outputs") : ["strategy", "strategies", "catalog", "overview"].includes(view.page)
    ? (usesStrategyInputs ? strategy.title : t("configuration.inputs")) : (groupName ? groupLabel(groupName) : t("configuration.runSettings"));
  const openField = (field: Field): void => {
    if (parsed.value && readPath(parsed.value, field.path) === undefined) edit(field.path, field.value);
    navigate({ page: view.page === "json" ? "json" : "field", path: field.path });
  };
  const fieldRow = (field: Field): React.ReactNode => {
    const schema = contract ? fieldSchema(contract.schema, field.path) : {};
    const included = !!parsed.value && readPath(parsed.value, field.path) !== undefined;
    const id = `tr-field-${instance.id}-${field.analysis}-${field.key}`;
    return <div key={field.path.join(".")} className={`tr-config-setting-row ${selection?.join(".") === field.path.join(".") ? "is-selected" : ""}`}>
      <label htmlFor={id}>{field.title}</label>
      <div className="tr-config-setting-control">{included ? <Form idPrefix={id} schema={schema as RJSFSchema} formData={readPath(parsed.value, field.path)} validator={validator}
        experimental_defaultFormStateBehavior={NO_DEFAULTS} omitExtraData={false} liveOmit={false}
        uiSchema={{ "ui:label": false, "ui:title": "", "ui:description": "", "ui:submitButtonOptions": { norender: true } }}
        onChange={(event) => { if (JSON.stringify(event.formData) !== JSON.stringify(readPath(parsed.value, field.path))) edit(field.path, event.formData); }}><span /></Form>
        : <Button type="text" icon={<PlusOutlined />} onClick={() => openField(field)}>{t("configuration.add")}</Button>}</div>
      {included ? <Button type="text" className="tr-config-remove" aria-label={`${t("configuration.remove")} ${field.title}`} onClick={() => edit(field.path, undefined)}>×</Button> : null}
    </div>;
  };
  const disabled = !supportedAnalysis || !executionSelection || resolving || !!resolutionError || !executionChoice.resolved || !draft || loading || saving || strategy.busy || strategy.invalid || conflict;
  const saveAction = <Button type={mobile ? "primary" : "default"} aria-label={t("configuration.save")} loading={saving} disabled={disabled || !dirty || !!parsed.error || !contract} onClick={() => void save()}>{t("configuration.save")}</Button>;
  const actions = <>{saveAction}
    <Button type="primary" aria-label={t("configuration.run")} disabled={disabled || dirty || running} onClick={() => void execute()}>{t("configuration.run")}</Button>
  </>;
  if (!workspace) {
    const fromFactor = !!instance.args.factorRef;
    const fromStrategy = instance.args.strategyTest;
    const entry = fromFactor ? "factor" : fromStrategy ? "strategy" : undefined;
    return <section className="tr-config-page" aria-label={t("configuration.title")}>
      {!embedded ? <header className="tr-function-header"><h1>{t("configuration.title")}</h1></header> : null}
      <div className="tr-config-start">
        <div className="tr-config-start-content">
          <FileTextOutlined className="tr-config-start-icon" aria-hidden="true" />
          <div className="tr-config-start-copy">
            <h2>{t("configuration.startTitle")}</h2>
            <p>{fromFactor ? t("configuration.factorReady", { factor: instance.args.factorAlias || instance.args.factorRef }) : fromStrategy ? fromStrategy.label : t("executionTopology.createFirst")}</p>
          </div>
          <div className="tr-config-start-actions">
            <Button type="primary" icon={<PlusOutlined />} loading={loading} onClick={() => void create(entry)}>
              {t(fromFactor ? "configuration.createFactorTest" : fromStrategy ? "catalogActions.testStrategy" : "configuration.create")}
            </Button>
            {entry ? <Button disabled={loading} onClick={() => void create()}>{t("configuration.create")}</Button> : null}
          </div>
        </div>
      </div>
    </section>;
  }
  return <section className="tr-config-page" data-detail={detail} data-view={view.page} aria-label={t("configuration.title")}>
    <header className="tr-config-topbar">
      {mobile && detail ? <Button className="tr-config-back" type="text" icon={<ArrowLeftOutlined />} aria-label={t("back")} onClick={back}>{t(["strategy", "strategies", "catalog"].includes(view.page) ? "configuration.strategies" : "configuration.title")}</Button> : !embedded ? <h1>{t("configuration.title")}</h1> : null}
      {!mobile || !detail ? <div className="tr-config-workspace">
        <div className="tr-config-test-type-control"><Select aria-label={t("configuration.analysis")} placeholder={t("configuration.chooseTestType")}
          value={planDraft ? analysis : undefined}
          options={testTypeOptions.map(option => ({ ...option, disabled: !supportedTypes.includes(option.value) }))}
          onChange={(value: string) => { setAnalysis(value); navigate({ page: "overview" }); }}
          disabled={!planDraft || !contract || !availableTypes.length || saving || strategy.busy} />
        </div>
        <Button type="text" icon={<PlusOutlined />} aria-label={t("configuration.create")} onClick={() => dirty ? setDiscard({ workspace: "" }) : void create()} disabled={saving || loading} >{!mobile ? t("configuration.create") : null}</Button>
        <Button type="text" icon={<ReloadOutlined />} aria-label={t("configuration.reload")} onClick={() => dirty ? setDiscard({ reload: true }) : setReload((value) => value + 1)} disabled={!workspace || saving} />
        <Button type="text" icon={<FolderOpenOutlined />} aria-label={t("configurationTemplates.title")}
          title={t("configurationTemplates.title")} disabled={!workspace || !draft || loading || saving || running || strategy.busy}
          onClick={() => setTemplatesOpen(true)}>{mobile ? null : t("configurationTemplates.title")}</Button>
        {planDraft && dirty ? <span className="tr-config-status" role="status">{t("configuration.unsaved")}</span> : null}
      </div> : null}
      <div className="tr-config-top-actions">{tab !== "results" ? mobile ? <Button type="text" aria-label={t("configuration.json")} title={t("configuration.json")} icon={<CodeOutlined />} disabled={!draft} onClick={() => {setTab("configuration");view.page === "json" ? back() : navigate({ page: "json" });}} /> :
        <label className="tr-config-json-toggle"><Switch size="small" aria-label={t("configuration.json")} disabled={!draft} checked={view.page === "json"} onChange={(checked) => {setTab("configuration");navigate(checked ? { page: "json" } : lastFormView.current);}} /><span>{t("configuration.json")}</span></label> : null}{!mobile && tab === "configuration" ? actions : tab === "execution" ? saveAction : null}</div>
    </header>
    {templatesOpen && draft && workspace ? <ConfigurationTemplates key={workspace} workspace={workspace} revision={draft.revision}
      dirty={planDraft ? hasUnsavedAuthoringChanges(planDraft) : dirty} onClose={() => setTemplatesOpen(false)} onApplied={value => {
        if (activeWorkspace.current !== workspace) return;
        setPlanDraft(createDraft(value.execution_plan || planFromConfiguration(value.payload), value.revision));
        setConflict(false);
        setTemplatesOpen(false);
        setResolutionEpoch(value => value + 1);
        setSubmission(null);
        setTab("execution");
        navigate({ page: "overview" }, true);
      }} /> : null}
    {conflict ? <Alert type="warning" showIcon message={t("configuration.conflict")} /> : null}
    {planDraft && availableTypes.length > 0 && !supportedAnalysis ? <Alert type="warning" showIcon message={t("configuration.unsupportedTestType")} /> : null}
    {schemaError ? <Alert type="error" showIcon message={t("configuration.schemaLoadFailed")} description={schemaError} action={<Button onClick={() => setSchemaRevision(value => value + 1)}>{t("retry")}</Button>} /> : null}
    {workspaceError ? <Alert type="error" showIcon message={t("configuration.workspaceLoadFailed")} description={workspaceError} action={<Button onClick={() => setReload(value => value + 1)}>{t("retry")}</Button>} /> : null}
    {instance.args.factorRef ? <Alert type="info" showIcon message={t("configuration.factorReady",{factor:instance.args.factorAlias||instance.args.factorRef})} action={<Button size="small" disabled={saving||loading} onClick={()=>dirty?setDiscard({factorTest:true}):void create("factor")}>{t("configuration.createFactorTest")}</Button>} /> : null}
    {loading ? <p className="tr-config-loading" role="status">{t("configuration.loading")}</p> : null}
    <Tabs className="tr-config-tabs" activeKey={tab} onChange={setTab} items={[
      {key:"execution",label:t("executionTopology.tab")},
      {key:"configuration",label:t("configuration.setup"),disabled:!supportedAnalysis},
      {key:"results",label:t("jobs.results"),disabled:!workspace},
    ]} />
    <div className="tr-config-execution" hidden={tab !== "execution"}>
      {planDraft ? <ExecutionTargetPicker requiresProducts={requiresProducts} initialize={planDraft.source === "load" || (planDraft.source === "form" && createdWorkspace.current === workspace)} disabled={!!planValue.error || loading || saving} value={executionChoice} onChange={changeExecution} onCapabilities={changeCapabilities} onRefresh={()=>setResolutionEpoch(value=>value+1)} resolving={resolving} error={resolutionError} /> : null}
    </div>
    {tab === "execution" ? null : tab === "results" ? <WorkspaceJobHistory key={workspace} workspace={workspace}
      defaultManager={submission && submission.workspace === workspace ? submission.manager : executionChoice.manager_id}
      submitted={submission && submission.workspace === workspace ? submission.jobs : []}
      onCleared={server => setSubmission(current => current && current.workspace === workspace && current.manager === server ? null : current)} /> :
     !draft ? !loading ? <Empty description={false} /> : null : !contract ? <p role="status">{t("configuration.loading")}</p> : <div className="tr-config-layout">
      <aside className="tr-config-sidebar" hidden={mobile && detail}>
        {usesStrategyInputs ? <><div className="tr-config-nav-heading"><button type="button" onClick={() => navigate({ page: "strategies" })}>{t("configuration.strategies")}</button>
          <Button type="text" size="small" icon={<PlusOutlined />} aria-label={t("configuration.addStrategy")} onClick={() => navigate({ page: "catalog" })} /></div>
        {strategy.navigation}</> : <button className="tr-config-input-nav" onClick={() => navigate({ page: "overview" })}>{t("configuration.inputs")}</button>}
        {groups.length || outputChoices.length || (analysis === "backtest" && contract.venue_editor) ? <div className="tr-config-nav-heading tr-config-settings-heading"><button type="button" onClick={() => navigate({ page: "settings" })}>{t("configuration.runSettings")}</button></div> : null}
        <Input.Search aria-label={t("configuration.search")} placeholder={t("configuration.search")} value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); }} allowClear />
        <div className="tr-config-nav-list">
          {analysis === "backtest" && contract.venue_editor ? <button type="button" className={view.page === "venues" ? "is-selected" : ""}
            aria-current={view.page === "venues" ? "page" : undefined} onClick={() => navigate({ page: "venues" })}>
            <span className="tr-config-nav-item-label"><DatabaseOutlined aria-hidden="true" /><span>{t("venueEditor.title")}</span></span>
            <span className="tr-config-chevron"><RightOutlined aria-hidden="true" /></span>
          </button> : null}
          {outputChoices.length > 0 ? <button type="button" className={view.page === "outputs" ? "is-selected" : ""}
            aria-current={view.page === "outputs" ? "page" : undefined} onClick={() => navigate({ page: "outputs" })}>
            <span className="tr-config-nav-item-label"><FileTextOutlined aria-hidden="true" /><span>{t("configuration.outputs")}</span></span>
            <span className="tr-config-chevron"><RightOutlined aria-hidden="true" /></span>
          </button> : null}
          {groups.map(([id, field]) => <button type="button" key={id} className={groupID === id ? "is-selected" : ""} aria-current={groupID === id ? "page" : undefined}
          onClick={() => navigate(view.page === "json" ? { page: "json", path: field.path.slice(0, -1) } : { page: "settings", id })}><span className="tr-config-nav-item-label">{settingsSection(field.group) === "data" ? <CalendarOutlined /> : settingsSection(field.group) === "funds" ? <DatabaseOutlined /> : <BarChartOutlined />}<span>{groupLabel(field)}</span></span><span className="tr-config-chevron"><RightOutlined aria-hidden="true" /></span></button>)}</div>
      </aside>
      <div className="tr-config-content" hidden={mobile && !detail}>
        {(view.page !== "outputs" || parsed.error) && (!mobile || detail) ? <div className="tr-config-panel-heading"><h2>{panelTitle}</h2></div> : null}
        {view.page === "json" ? <CodeView text={planDraft!.text} schema={documentSchema!} path={view.path?["run_spec","configuration",...view.path]:undefined} onChange={text=>setPlanDraft(current=>current?{...current,text,source:"json"}:current)} applyExternal={planDraft!.source !== "json"} /> :
          parsed.error ? <Alert type="error" showIcon message={t("configuration.invalidJSON")} action={<Button onClick={() => navigate({ page: "json" })}>{t("configuration.json")}</Button>} /> :
          ["overview", "strategy", "strategies", "catalog"].includes(view.page) ? usesStrategyInputs ? <>{strategy.content}{analysisOptions?.root_inputs ? <TestInputs rootLevel schema={contract.input_schemas?.[analysis]} analysis={analysis} scopeKey={workspace} text={draft.text} onChange={change} /> : null}</> : <TestInputs schema={contract.input_schemas?.[analysis]} defaults={contract.input_defaults?.[analysis]} analysis={analysis} scopeKey={workspace} text={draft.text} onChange={change} /> :
          view.page === "venues" && contract.venue_editor ? <VenueEditor
            analysis={(readPath(parsed.value, ["analyses", "backtest"]) as JSONObject) || {}}
            schema={fieldSchema(contract.schema, ["analyses", "backtest", "execution", "settings", "venues"])}
            contract={contract.venue_editor}
            strategyIDs={[
              ...configurationStrategies(draft.text).map(({ binding }) => String(binding.strategy_id || binding.target_strategy_id || "").trim()),
              ...[readPath(parsed.value, ["analyses", "backtest", "groups"])]
                .flatMap(groups => Array.isArray(groups) ? groups.map(group => String(group?.id || "").trim()) : []),
            ].filter(Boolean)}
            onChange={value => edit(["analyses", "backtest"], value)} /> :
          view.page === "outputs" ? <OutputChoices label={t("configuration.outputs")} showHeading
            value={Array.isArray(selectedOutputs) ? selectedOutputs : []} onChange={changeOutputs}
            options={outputChoices.map(item => ({
              value: item.name, label: i18n.language.startsWith("en") ? item.label_en || item.label : item.label,
            }))} /> : groupFields.length ? <div className="tr-config-field-editor">{groupFields.map(fieldRow)}</div> :
          <div className="tr-config-setting-catalog"><Input.Search aria-label={t("configuration.search")} placeholder={t("configuration.search")} value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); }} allowClear />
            <div className="tr-config-choice-list">{runtimeCatalog.slice((page - 1) * 12, page * 12).map((field) => <button type="button" key={field.path.join(".")} onClick={() => openField(field)}><span>{field.title}</span><span className="tr-config-chevron">{readPath(parsed.value, field.path) === undefined ? <PlusOutlined aria-hidden="true" /> : <RightOutlined aria-hidden="true" />}</span></button>)}</div>
            <Pagination simple size="small" current={page} total={runtimeCatalog.length} pageSize={12} onChange={setPage} hideOnSinglePage /></div>}
        {validationErrors.length ? <details className="tr-config-validation tr-config-validation-details"><summary>{t("configuration.validation", { count: validationErrors.length })}</summary>
          <ul>{validationErrors.map((item, index) => <li key={index}>{item.stack || item.message}</li>)}</ul></details> : null}
      </div>
    </div>}
    {mobile && draft && tab === "configuration" ? <footer className="tr-config-mobile-actions">{["strategy", "field", "outputs", "venues", "json"].includes(view.page) ? saveAction : actions}</footer> : null}
    <Modal open={discard !== null} title={t("configuration.discardTitle")} onCancel={() => setDiscard(null)}
      okText={t("configuration.discard")} cancelText={t("configuration.keepEditing")} onOk={() => {
        const next = discard; setDiscard(null);
        if (next?.reload) setReload((value) => value + 1);
        else if (next?.factorTest) void create("factor");
        else if (next?.workspace) setWorkspace(next.workspace);
        else void create();
      }}>{t("configuration.discardHint")}</Modal>
  </section>;
}
