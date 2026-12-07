import { catalogRows, catalogSearchMatches, catalogIdentity as identity, catalogTitle as title } from "../catalog-search.ts";
import { sourceIdentity } from "../source-model.ts";
import React, { useEffect, useMemo, useRef, useState } from "react";
import { Button, Input, Select, Spin, Tabs, Tag } from "antd";
import { PlayCircleOutlined, PlusOutlined, ReloadOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";
import {useAuth} from "../auth.tsx";
import {FactorFamilyEditor} from "../components/factor-family-editor.tsx";
import {ProductTree} from "../components/product-tree.tsx";
import {FactorSetDetail} from "../components/factor-set-detail.tsx";
import {FactorSetEditor} from "../components/factor-set-editor.tsx";
import { StrategyDetail } from "../components/strategy-detail.tsx";
import {FactorFamilyDetail} from "../components/factor-family-detail.tsx";
import { FactorDetail } from "../components/factor-detail.tsx";
import { FunctionPage } from "../components/function-page.tsx";
import { PropertyGroups } from "../components/property-groups.tsx";
import { TRDataTable } from "../components/data-table.tsx";
import { DetailsPanel } from "../components/details-panel.tsx";
import { LibraryCreate } from "../components/library-create.tsx";
import {ProductGroupDetail} from "../components/product-group-detail.tsx";
import { ProductGroupEditor } from "../components/product-group-editor.tsx";
import { CategoryEditor } from "../components/category-editor.tsx";
import { CategoryCompositionEditor } from "../components/category-composition-editor.tsx";
import { ProductCategoryDetail } from "../components/product-category-detail.tsx";
import { ResultView } from "../components/result-view.tsx";
import { ObjectReference } from "../components/object-reference.tsx";
import { request } from "../configuration/api.ts";
import { notify } from "../notifications/core.ts";
import { formatDate } from "../format.ts";
import { usePageInstance } from "../page-instance.ts";
import { useCompactLayout } from "../configuration/layout.ts";

type Row = Record<string, any>;
type Domain = "products" | "factors" | "strategies";
const tabsByDomain = { products: ["products", "tree", "groups", "sources", "categories", "reference"], factors: ["factors", "families", "sets"], strategies: ["public", "mine", "subordinates", "shared", "strategyFamilies"] };
const owner = (row: Row): string => String(row.owner_username || row.owner || row.owner_ref || "—");
const family = (row: Row): string => String(row.factor_family_alias || row.family_alias || row.identity?.family_alias || row.family_ref || "—");
const ownerLink = (row: Row): React.ReactNode => {
  const ref = owner(row);
  return ref === "—" || ref.startsWith("__") ? ref : <ObjectReference value={{ kind: "user", ref, label: row.owner_alias || ref }} />;
};
const familyLink = (row: Row): React.ReactNode => {
  const label = family(row), ref = String(row.factor_family_ref || row.family_ref || row.identity?.family_ref || (label === "—" ? "" : label));
  return ref ? <ObjectReference value={{ kind: "factorFamily", ref, label, owner: row.family_owner_username || row.identity?.family_owner_username, familyAlias:row.factor_family_alias||row.identity?.family_alias, versionRef:row.family_formula_fingerprint||row.identity?.family_formula_fingerprint }} /> : "—";
};

export function CatalogPage({ domain = "products" }: { domain?: Domain }): React.ReactElement {
  const { t } = useTranslation(), mobile = useCompactLayout(), instance = usePageInstance();
  const {session}=useAuth();
  const [specialEditor,setSpecialEditor]=useState<"family"|"set"|null>(null),[editingSpecial,setEditingSpecial]=useState(false);
  const [editingFactor,setEditingFactor]=useState(false);
  const [tab, setTab] = useState(tabsByDomain[domain].includes(instance.args.section||"")?instance.args.section!:tabsByDomain[domain][0]);
  const [rows, setRows] = useState<Row[]>([]), [total, setTotal] = useState(0);
  const [query, setQuery] = useState(""), [familyFilter, setFamilyFilter] = useState<string>(), [ownerFilter, setOwnerFilter] = useState<string>();
  const [categoryScope, setCategoryScope] = useState<"all" | "source" | "user">("all");
  const [page, setPage] = useState(1), [size, setSize] = useState(20), [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(false), [error, setError] = useState("");
  const [selected, setSelected] = useState<Row | null>(null), [detail, setDetail] = useState<Row | null>(null), [detailError, setDetailError] = useState("");
  const [creating, setCreating] = useState(false), [detailOpen, setDetailOpen] = useState(false);
  const [groupCreating, setGroupCreating] = useState(false), [groupEditing, setGroupEditing] = useState(false), [categoryCreating, setCategoryCreating] = useState(false), [categoryComposing, setCategoryComposing] = useState(false), [categoryEditing, setCategoryEditing] = useState(false), [categoryRefreshBusy, setCategoryRefreshBusy] = useState(false);
  const serverPaged = domain === "strategies" && !["public", "strategyFamilies"].includes(tab);
  useEffect(() => {
    if (tab === "reference" || tab === "tree") { setRows([]); return; }
    const controller = new AbortController(); setLoading(true); setError("");
    const url = domain === "strategies" ? ["public", "strategyFamilies"].includes(tab) ? "/api/strategy-library/factor-strategies" : `/api/strategy-library/strategies?scope=${tab}&page=${page}&limit=${size}&query=${encodeURIComponent(query)}`
      : tab === "products" ? "/api/product-library/products" : tab === "groups" ? "/api/product-library/product-groups?view=summary" : tab === "sources" ? "/api/product-library/data-sources" : tab === "categories" ? "/api/product-library/categories"
      : tab === "families" ? "/api/factor-library/families" : tab === "sets" ? "/api/factor-library/factor-sets" : "/api/factor-library/factors";
    const timer = setTimeout(() => {
      void request(url, { signal: controller.signal }).then((data) => {
        if (controller.signal.aborted) return;
        const items = catalogRows(data, domain, tab);
        setRows(items); setTotal(data.total ?? items.length);
      }).catch((reason) => { if (!controller.signal.aborted) setError(reason.message); }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, serverPaged ? 200 : 0);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [domain, tab, serverPaged, serverPaged ? page : 0, serverPaged ? size : 0, serverPaged ? query : "", revision]);
  useEffect(() => {
    setDetail(null); setDetailError(""); setGroupEditing(false); if (!selected) return;
    const controller = new AbortController(), ref = encodeURIComponent(identity(selected));
    const url = tab === "factors" ? `/api/factor-library/factors/detail?factor_ref=${ref}${selected.owner_username ? `&owner_username=${encodeURIComponent(selected.owner_username)}` : ""}`
      : domain === "strategies" && !["public", "strategyFamilies"].includes(tab) ? `/api/strategy-library/strategies/${ref}?include_source=0`
      : tab === "groups" ? `/api/product-library/product-groups/${ref}` : null;
    if (!url) { setDetail(selected); return; }
    void request(url, { signal: controller.signal }).then((data) => { if (!controller.signal.aborted) setDetail(data); }).catch((reason) => { if (!controller.signal.aborted) setDetailError(reason.message); });
    return () => controller.abort();
  }, [selected, tab, domain]);
  useEffect(()=>{
    if(tab!=="families"||!selected||selected.family_ref||loading)return;
    const matches=rows.filter(row=>row.factor_family_alias===selected.factor_family_alias&&row.owner_username===selected.owner_username&&(!selected.family_formula_fingerprint||row.family_formula_fingerprint===selected.family_formula_fingerprint));
    if(matches.length===1&&matches[0].family_ref)setSelected(matches[0]);
  },[rows,selected,loading,tab]);
  const openedLink=useRef(false);
  useEffect(()=>{
    if(openedLink.current)return;
    const mode=instance.args.catalogMode;
    if(mode==="create"){
      openedLink.current=true;
      if(domain==="strategies")setTab("mine");
      if(tab==="families")setSpecialEditor("family");else if(tab==="sets")setSpecialEditor("set");else if(domain!=="products")setCreating(true);
      return;
    }
    const ref=instance.args.catalogRef;
    if(ref&&domain==="strategies"&&!["public","strategyFamilies"].includes(tab)){
      // Resolve an immutable strategy directly, even beyond the current page.
      // The normal detail request remains the authorization boundary.
      openedLink.current=true;setSelected({strategy_ref:ref});if(mobile)setDetailOpen(true);return;
    }
    if(!ref||loading||!rows.length)return;
    const matches=rows.filter(row=>(identity(row)===ref||row.factor_family_alias===ref||row.alias===ref)&&(!instance.args.catalogOwner||owner(row)===instance.args.catalogOwner));
    if(matches.length!==1)return; // Never resolve an ambiguous alias to someone else's object.
    openedLink.current=true;setSelected(matches[0]);if(mobile)setDetailOpen(true);
    if(mode==="edit"&&owner(matches[0])===session?.username){if(tab==="families"||tab==="sets")setEditingSpecial(true);else if(tab==="factors")setEditingFactor(true);}
  },[rows,loading,tab,domain,instance.args,mobile,session?.username]);
  const displayTitle = (row: Row): string => row.template_ref ? t(`configuration.templates.${row.template_ref.split(":").pop()}`, { defaultValue: title(row) }) : title(row);
  const filtered = useMemo(() => rows.filter((row) => (serverPaged || catalogSearchMatches(query, [displayTitle(row), family(row), owner(row)], domain === "products" ? [row.desc, row.exchange] : [])) && (!familyFilter || family(row) === familyFilter) && (!ownerFilter || owner(row) === ownerFilter) && (tab !== "categories" || categoryScope === "all" || (categoryScope === "source" ? !!row.source_managed : !row.source_managed))), [rows, query, familyFilter, ownerFilter, serverPaged, tab, categoryScope, t]);
  const visible = serverPaged ? filtered : filtered.slice((page - 1) * size, page * size);
  const label = (key: string): string => t(domain === "strategies" ? `library.scopes.${key}` : `catalog.${key}`);
  const select = (row: Row): void => {setEditingFactor(false); if (tab === "sources") { instance.open("source-detail", {sourceFamilyId: sourceIdentity(row)}); return; } if (tab === "products") { instance.open("product-detail", { productName: row.name || row.code || row.id, productTitle: row.desc || row.name || row.code }); return; } setSelected(row); if (mobile) setDetailOpen(true); };
  const groupDetail = (detail as Row | null)?.group ?? detail ?? selected;
  const categoryDetail = (detail as Row | null) ?? selected;
  const canEditCategory = !!categoryDetail && (!categoryDetail.source_managed || (
    categoryDetail.editability?.category_title === "super_admin"
    && session?.admin_capabilities?.includes("admin_console:manage") === true
  ));
  const refreshComposition = async (): Promise<void> => {
    const categoryId = String(categoryDetail?.id || "");
    if (!categoryId || categoryRefreshBusy) return;
    setCategoryRefreshBusy(true);
    setDetailError("");
    try {
      const result = await request(`/api/product-library/categories/${encodeURIComponent(categoryId)}/refresh`, { method: "POST" });
      const value = result.category as Row | undefined;
      if (!value?.id) throw new Error(t("category.invalidCompositionResponse"));
      setSelected(value); setDetail(value); setRevision(current => current + 1);
      notify({ code: "category.refresh.success", type: "success", message: t("operations.saved") });
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : String(reason);
      setDetailError(message);
      notify({ code: "category.refresh.failed", type: "error", message: t("operations.refreshFailed"), description: message });
    } finally { setCategoryRefreshBusy(false); }
  };
  const openStrategyTest = (row: Row): void => {
    if (typeof row.template_ref !== "string" || typeof row.revision_ref !== "string") return;
    setDetailOpen(false);
    instance.open("test-bench", { testTab: "configuration", strategyTest: {
      templateRef: row.template_ref, revisionRef: row.revision_ref, label: displayTitle(row),
    } });
  };
  const specialKind=tab==="families"?"family":tab==="sets"?"set":null;
  const relatedJobArgs=(kind:string,ref:string,ownerRef:string,alias:string,ownerUsername:string)=>({
    jobObjectKind:kind,
    ...(ref?{jobObjectRef:ref}:{}),
    ...(ownerRef?{jobObjectOwnerRef:ownerRef}:{}),
    ...(alias?{jobObjectAlias:alias}:{}),
    ...(ownerUsername==="__public_jobs__"?{jobScope:"server" as const}:ownerUsername===session?.username?{jobScope:"mine" as const}:ownerUsername?{jobScope:"subordinates" as const,jobUsername:ownerUsername}:{jobScope:"server" as const}),
  });
  const openFactorJobs=():void=>{
    const factor=(detail as Row|null)?.factor||selected||{};
    const ref=String(factor.ref||factor.factor_ref||"");
    if(ref)instance.open("jobs",relatedJobArgs("factor",ref,"",String(factor.alias||factor.factor_alias||ref),String(factor.owner_username||"")));
  };
  const openFactorTestFor=(factor:Row):void=>{
    const ref=String(factor.ref||factor.factor_ref||"");
    if(ref)instance.open("test-bench",{testTab:"configuration",factorRef:ref,factorAlias:String(factor.alias||factor.factor_alias||ref),catalogOwner:String(factor.owner_username||"")});
  };
  const openFactorTest=():void=>openFactorTestFor((detail as Row|null)?.factor||selected||{});
  const openFamilyJobs=():void=>{
    const row=(detail as Row|null)?.family||selected||{};
    const alias=String(row.factor_family_alias||row.name||row.id||"");
    if(alias)instance.open("jobs",relatedJobArgs("family","",String(row.factor_owner_ref||row.owner_ref||""),alias,String(row.owner_username||"")));
  };
  const specialSaved=(value:Row):void=>{setSpecialEditor(null);setEditingSpecial(false);const next:Row={...selected,...value,owner_username:value.owner_username||selected?.owner_username||session?.username};if(specialKind==="family"){delete next.family_ref;next.factor_family_alias=value.factor_family_alias||value.id||value.name||selected?.factor_family_alias;}setSelected(next);setRevision(current=>current+1);};
  const specialForm=(kind:"family"|"set",editing:boolean):React.ReactElement=>kind==="family"?<FactorFamilyEditor initialSource={instance.args.catalogSource} family={editing?selected||undefined:undefined} onSaved={specialSaved} onCancel={()=>{setSpecialEditor(null);setEditingSpecial(false);}}/>:<FactorSetEditor value={editing?selected||undefined:undefined} onSaved={specialSaved} onCancel={()=>{setSpecialEditor(null);setEditingSpecial(false);}}/>;
  const categoryContents = categoryEditing
    ? <CategoryEditor category={categoryDetail as Row} onCancel={() => setCategoryEditing(false)} onDeleted={() => { setCategoryEditing(false); setSelected(null); setDetail(null); setRevision(value => value + 1); }} onSaved={(value) => { setCategoryEditing(false); setSelected(value); setDetail(value); setRevision(current => current + 1); }} />
    : <div className="tr-group-detail">
      <ProductCategoryDetail key={identity(selected || {})} value={categoryDetail as Row} categories={rows} />
      {categoryDetail?.is_composite && !categoryDetail?.source_managed
        ? <Button loading={categoryRefreshBusy} onClick={() => void refreshComposition()}>{t("category.refreshComposition")}</Button>
        : null}
      {canEditCategory
        ? <Button onClick={() => setCategoryEditing(true)}>{t("category.edit")}</Button>
        : null}
    </div>;
  const originalContents = domain === "strategies" && tab === "public" && selected?.template_ref
    ? <div className="tr-group-detail">
      <div className="tr-inline-actions">
        <Tag title={selected.revision_ref}>{`r${String(selected.revision_ref || "—").split(":").pop()}`}</Tag>
        <Button type="primary" icon={<PlayCircleOutlined />} disabled={!selected.revision_ref}
          onClick={() => openStrategyTest(selected)}>{t("catalogActions.testStrategy")}</Button>
      </div>
      <p>{selected.description}</p>
      {detailOpen ? <PropertyGroups groups={[{
        key: "parameters", title: t("configuration.strategyParameterDefaults"),
        items: (selected.configuration_schema?.fields ?? [])
          .filter((field: Row) => field.default !== undefined)
          .map((field: Row) => ({
            key: field.key,
            label: t(`configuration.strategyFields.${field.key}`, { defaultValue: field.label }),
            value: field.default,
            render: (value: unknown) => t(`configuration.values.${String(value)}`, { defaultValue: String(value) }),
          })),
      }]} /> : null}
    </div>
    : tab === "sets" && selected
    ? <FactorSetDetail key={identity(selected)} value={selected} />
    : detailError ? <div role="alert">{detailError}</div>
    : tab === "categories" ? categoryContents
    : tab === "groups" && groupEditing ? <ProductGroupEditor group={groupDetail as Row} onCancel={() => setGroupEditing(false)} onDeleted={() => { setGroupEditing(false); setSelected(null); setDetail(null); setRevision(value => value + 1); }} onSaved={(value) => { setGroupEditing(false); setSelected(value); setDetail({ group: value } as Row); setRevision(current => current + 1); }} />
    : tab === "families" && selected ? <FactorFamilyDetail key={identity(selected)} family={selected} onOpenRelatedJobs={openFamilyJobs} onOpenFactorTest={openFactorTestFor} onChanged={() => { setSelected(null); setDetailOpen(false); setRevision(value => value + 1); }} />
    : tab === "factors" ? <FactorDetail key={identity(selected || {})} detail={detail} />
    : domain === "strategies" && !["public", "strategyFamilies"].includes(tab) ? <StrategyDetail initialEdit={instance.args.catalogMode === "edit"} onRemoved={() => { setSelected(null); setDetailOpen(false); setRevision(value => value + 1); }} key={identity(selected || {})} detail={detail} onUpdated={(value) => { setSelected(value); setRevision(current => current + 1); }} />
    : tab === "groups" ? <div className="tr-group-detail"><ProductGroupDetail key={identity(selected || {})} value={groupDetail as Row} /><Button onClick={() => setGroupEditing(true)}>{t("productGroup.edit")}</Button></div>
    : <ResultView value={detail} />;
  const canEditSpecial=!!specialKind&&!!selected&&(owner(selected)===session?.username||(specialKind==="family"&&session?.role==="super_admin"&&(selected.source==="public"||selected.factor_kind==="public")));
  const contents=editingSpecial&&specialKind?specialForm(specialKind,true):editingFactor?(detailError?<div role="alert">{detailError}</div>:!detail?<Spin/>:<LibraryCreate kind="factor" factor={{...(detail?.factor||selected),...(detail?.family?.owner_username?{family_owner_username:detail.family.owner_username}: {})} as Row} onCancel={()=>setEditingFactor(false)} onCreated={value=>{setEditingFactor(false);setSelected(value);setRevision(current=>current+1);}}/>):<>{originalContents}{tab==="factors"&&selected?<div className="tr-inline-actions"><Button onClick={openFactorTest}>{t("catalogActions.testFactor")}</Button><Button onClick={openFactorJobs}>{t("jobs.relatedObject")}</Button>{owner((detail as Row|null)?.factor||selected)===session?.username?<Button onClick={()=>setEditingFactor(true)}>{t("catalogActions.editFactor")}</Button>:null}</div>:null}{canEditSpecial?<div className="tr-inline-actions"><Button onClick={()=>setEditingSpecial(true)}>{t("configuration.edit")}</Button></div>:null}</>;
  if(specialEditor)return <FunctionPage title={t(specialEditor==="family"?"catalogActions.newFamily":"catalogActions.newSet")}>{specialForm(specialEditor,false)}</FunctionPage>;
  if (creating) return <FunctionPage title={t(domain === "factors" ? "editor.newFactor" : "editor.newStrategy")}><LibraryCreate kind={domain === "factors" ? "factor" : "strategy"} onCancel={() => setCreating(false)} onCreated={() => { setCreating(false); setRevision((value) => value + 1); }} /></FunctionPage>;
  if (groupCreating) return <FunctionPage title={t("productGroup.create")}><ProductGroupEditor onCancel={() => setGroupCreating(false)} onDeleted={() => setGroupCreating(false)} onSaved={(value) => { setGroupCreating(false); setRevision((revision) => revision + 1); setSelected(value); }} /></FunctionPage>;
  if (categoryCreating) return <FunctionPage title={t("category.create")}><CategoryEditor onCancel={() => setCategoryCreating(false)} onDeleted={() => setCategoryCreating(false)} onSaved={(value) => { setCategoryCreating(false); setRevision((revision) => revision + 1); setSelected(value); }} /></FunctionPage>;
  if (categoryComposing) return <FunctionPage title={t("category.compose")}><CategoryCompositionEditor onCancel={() => setCategoryComposing(false)} onSaved={(value) => { setCategoryComposing(false); setRevision(current => current + 1); setSelected(value); setDetail(value); }} /></FunctionPage>;
  return <FunctionPage title={t(`nav.${domain}`)} actions={<><Button type="text" icon={<ReloadOutlined />} aria-label={t("configuration.reload")} onClick={() => setRevision((value) => value + 1)} />{domain === "products" && tab === "groups" ? <Button type="primary" icon={<PlusOutlined />} onClick={() => setGroupCreating(true)}>{t("productGroup.create")}</Button> : null}{domain === "products" && tab === "categories" ? <><Button onClick={() => setCategoryComposing(true)}>{t("category.compose")}</Button><Button type="primary" icon={<PlusOutlined />} onClick={() => setCategoryCreating(true)}>{t("category.create")}</Button></> : null}{domain !== "products" ? <Button type="primary" aria-label={t(domain === "factors" ? specialKind==="family"?"catalogActions.newFamily":specialKind==="set"?"catalogActions.newSet":"editor.newFactor" : "editor.newStrategy")} icon={<PlusOutlined />} onClick={() => {if(specialKind)setSpecialEditor(specialKind);else setCreating(true);}}>{t(domain === "factors" ? specialKind==="family"?"catalogActions.newFamily":specialKind==="set"?"catalogActions.newSet":"editor.newFactor" : "editor.newStrategy")}</Button> : null}</>}>
    <Tabs className="tr-workbench-tabs" activeKey={tab} onChange={(value) => { setTab(value); setPage(1); setRows([]); setSelected(null);setEditingSpecial(false);setEditingFactor(false); setQuery(""); setOwnerFilter(undefined); setFamilyFilter(undefined); }} items={tabsByDomain[domain].map((key) => ({ key, label: label(key) }))} />
    {tab === "tree" ? <ProductTree/> : tab === "reference" ? <ReferenceLookup /> : <>
    <div className="tr-library-filters"><Input.Search allowClear aria-label={t(domain === "products" && tab === "products" ? "market.productSearch" : "library.search")} placeholder={t(domain === "products" && tab === "products" ? "market.productSearch" : "library.search")} value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); }} />
      {domain === "factors" ? <Select allowClear aria-label={t("library.allFamilies")} placeholder={t("library.allFamilies")} value={familyFilter} options={[...new Set(rows.map(family))].filter((name) => name !== "—").map((name) => ({ value: name, label: name }))} onChange={(value) => { setFamilyFilter(value); setPage(1); }} /> : null}
      {tab === "categories" ? <Select aria-label={t("category.scopeFilter")} value={categoryScope} options={["all", "source", "user"].map((value) => ({ value, label: t(`category.scopes.${value}`) }))} onChange={(value) => { setCategoryScope(value); setPage(1); }} /> : null}
      {!serverPaged && domain !== "products" ? <Select allowClear aria-label={t("library.allOwners")} placeholder={t("library.allOwners")} value={ownerFilter} options={[...new Set(rows.map(owner))].filter((name) => name !== "—").map((name) => ({ value: name, label: name }))} onChange={(value) => { setOwnerFilter(value); setPage(1); }} /> : null}
      <Button onClick={() => { setQuery(""); setFamilyFilter(undefined); setOwnerFilter(undefined); setCategoryScope("all"); setPage(1); }}>{t("library.reset")}</Button></div>
    <TRDataTable rows={visible} rowKey={identity} rowSelection={{ type: "radio", selectedRowKeys: selected ? [identity(selected)] : [], onSelect: select }} loading={loading} error={error} pagination={{ page, pageSize: size, total: serverPaged ? total : filtered.length, onChange: (p, s) => { setPage(p); setSize(s); } }} columns={[
      { title: t(domain === "products" && tab === "products" ? "market.identifier" : "editor.name"), key: "name", render: (_: unknown, row: Row) => <div><button className={`tr-table-link ${selected && identity(row) === identity(selected) ? "is-selected" : ""}`} onClick={() => select(row)}>{displayTitle(row)}</button>{mobile ? <small className="tr-library-row-meta">{domain === "products" ? [row.exchange, row.desc].filter(Boolean).join(" · ") : <>{domain === "factors" ? familyLink(row) : null}{domain === "factors" ? " · " : null}{ownerLink(row)}</>}</small> : null}</div> },
      ...(domain === "factors" ? [{ title: t("catalog.families"), key: "family", responsive: ["md"] as "md"[], render: (_: unknown, row: Row) => familyLink(row) }] : []),
      ...(domain === "products" ? [
        ...(tab === "sources" ? [
          { title: t("sources.provider"), dataIndex: "provider_kind" },
          { title: t("sources.frequencies"), key: "frequencies", render: (_: unknown, row: Row) => row.availability?.frequency_names?.join(" · ") || "—" },
          { title: t("sources.products"), key: "products", render: (_: unknown, row: Row) => row.availability?.product_count ?? "—" },
        ] : tab === "products" ? [{ title: t("market.exchange"), dataIndex: "exchange", responsive: ["md"] as "md"[] }] : []),
        ...(tab === "products" ? [{ title: t("market.description"), dataIndex: "desc", responsive: ["md"] as "md"[] }] : []),
      ] : [
      { title: t("library.version"), key: "version", responsive: ["md"] as "md"[], render: (_: unknown, row: Row) => <span className="tr-version-ref" title={row.current_revision?.revision_ref || row.revision_ref || row.ref}>{row.version || row.current_revision?.revision_ref || row.revision_ref || row.ref || "—"}</span> },
      { title: t("library.owner"), key: "owner", responsive: ["md"] as "md"[], render: (_: unknown, row: Row) => ownerLink(row) },
      { title: t("jobs.updated"), dataIndex: "updated_at", responsive: ["lg"] as "lg"[], render: (value: string) => value ? formatDate(value, { dateStyle: "medium", timeStyle: "short" }) : "—" },
      ]),
    ]} />
    {selected && !mobile && !detailOpen ? <section className="tr-library-detail"><header><h2>{displayTitle(selected)}</h2><Button onClick={() => setDetailOpen(true)}>{t("details")}</Button></header><div className="tr-library-meta">{domain === "factors" && family(selected) !== "—" ? <span>{familyLink(selected)}</span> : null}{tab !== "categories" && owner(selected) !== "—" ? <span>{ownerLink(selected)}</span> : null}{!selected.template_ref && (selected.version || selected.current_revision?.revision_number) ? <Tag>{selected.version || `r${selected.current_revision.revision_number}`}</Tag> : null}</div>{contents}</section> : null}
    </>}
    {selected && detailOpen ? <DetailsPanel title={displayTitle(selected)} onClose={() => setDetailOpen(false)}>{contents}</DetailsPanel> : null}
  </FunctionPage>;
}

function ReferenceLookup(): React.ReactElement {
  const { t } = useTranslation(); const [kind, setKind] = useState("contract"), [ref, setRef] = useState(""), [lookup, setLookup] = useState("");
  const [value, setValue] = useState<unknown>(null);
  useEffect(() => { if (!lookup) { setValue(null); return; } const controller = new AbortController();
    void request(`/api/report-references/validate?kind=${encodeURIComponent(kind)}&target_ref=${encodeURIComponent(lookup)}`, { signal: controller.signal }).then(setValue).catch((reason) => { if (!controller.signal.aborted) setValue({ error: reason.message }); });
    return () => controller.abort();
  }, [lookup, kind]);
  return <><div className="tr-library-filters"><Select aria-label={t("catalog.reference")} value={kind} onChange={setKind} options={["contract", "continuous-contract", "factor", "strategy"].map((value) => ({ value, label: t(`library.references.${value}`) }))} /><Input.Search aria-label={t("catalog.referenceHint")} placeholder={t("catalog.referenceHint")} value={ref} onChange={(event) => setRef(event.target.value)} onSearch={setLookup} /></div><ResultView value={value} /></>;
}
