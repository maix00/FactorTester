import React, { useEffect, useMemo, useState } from "react";
import { Input, Select, Spin, Tag } from "antd";
import { useTranslation } from "react-i18next";
import { usePageInstance } from "../page-instance.ts";
import { request } from "../configuration/api.ts";
import { TRDataTable } from "./data-table.tsx";
import { ObjectReference } from "./object-reference.tsx";
import { ProductDefinitionDetail } from "./product-definition-detail.tsx";
import { PropertyGroups } from "./property-groups.tsx";

type Row = Record<string, any>;
const PAGE_SIZE = 25;

function categoryOwner(value: Row): string {
  const raw = String(value.owner_username || value.owner_ref || "");
  return raw.startsWith("user:") ? raw.slice("user:".length) : raw;
}

function categorySources(value: Row): string[] {
  const paths = Array.isArray(value.path_sources) ? value.path_sources : [];
  return [...new Set([
    ...(Array.isArray(value.source_ids) ? value.source_ids : []),
    ...paths.flatMap((item: Row) => Array.isArray(item?.source_ids) ? item.source_ids : []),
  ].map((item) => String(item || "").trim()).filter(Boolean))].sort();
}

export function ProductCategoryDetail({
  value,
  categories = [],
}: {
  value: Row;
  categories?: Row[];
}): React.ReactElement {
  const { t } = useTranslation(), instance = usePageInstance();
  const id = String(value.id || "");
  const owner = categoryOwner(value);
  const sources = useMemo(() => categorySources(value), [value]);
  const categoryNames = useMemo(() => new Map(categories.map((item) => [
    String(item.id || ""), String(item.title_zh || item.alias || item.name || item.id || ""),
  ])), [categories]);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [sourceId, setSourceId] = useState<string>();
  const [page, setPage] = useState(1);
  const [rows, setRows] = useState<Row[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setQuery(search.trim());
      setPage(1);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    if (!id) {
      setRows([]);
      setTotal(0);
      return;
    }
    const controller = new AbortController();
    const params = new URLSearchParams({
      category_id: id,
      page: String(page),
      limit: String(PAGE_SIZE),
    });
    if (query) params.set("query", query);
    if (sourceId) params.set("data_source", sourceId);
    setLoading(true);
    setError("");
    void request(`/api/product-library/products?${params}`, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        if (!Array.isArray(result.products) || !Number.isFinite(result.total)) {
          throw new Error(t("category.invalidProductsResponse"));
        }
        setRows(result.products);
        setTotal(result.total);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : String(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [id, page, query, sourceId, t]);

  const parentIds: string[] = Array.isArray(value.parent_category_ids)
    ? value.parent_category_ids.map((item: unknown) => String(item)).filter(Boolean)
    : [];

  return <section className="tr-category-detail">
    <PropertyGroups groups={[{ key: "ownership", title: t("category.ownership"), items: [
      { key: "origin", label: t("category.origin"), value: value.source_managed ? t("category.sourceManaged") : t("category.userManaged") },
      ...(!value.source_managed ? [{ key: "owner", label: t("library.owner"), value: owner,
        render: () => <ObjectReference value={{ kind: "user", ref: owner, label: value.owner_alias || owner }} /> }] : []),
      ...(parentIds.length ? [{ key: "parents", label: t("category.parents"), value: parentIds.join(", "),
        render: () => <span>{parentIds.map((parent) => <Tag key={parent}>{categoryNames.get(parent) || parent}</Tag>)}</span> }] : []),
      ...(sources.length ? [{ key: "sources", label: t("category.sourceBundles"), value: sources.join(", "),
        render: () => <span>{sources.map((source) => <Tag key={source}>{t("bundleName")}: {source}</Tag>)}</span> }] : []),
    ]}]} />

    <ProductDefinitionDetail value={value} category showOwner={false} />

    <section className="tr-category-members" aria-label={t("category.products")}>
      <header className="tr-category-members-header">
        <h3>{t("category.products")}</h3>
        <Tag>{t("category.productCount", { count: total })}</Tag>
      </header>
      <div className="tr-library-filters">
        <Input.Search allowClear aria-label={t("category.searchProducts")} placeholder={t("category.searchProducts")}
          value={search} onChange={(event) => setSearch(event.target.value)} onSearch={(value) => setSearch(value)} />
        {sources.length > 1 ? <Select allowClear aria-label={t("category.filterBundle")} placeholder={t("category.filterBundle")}
          value={sourceId} options={sources.map((source) => ({ value: source, label: `${t("bundleName")}: ${source}` }))}
          onChange={(value) => { setSourceId(value); setPage(1); }} /> : null}
      </div>
      <Spin spinning={loading}>
        <TRDataTable<Row> rows={rows} rowKey={(row) => String(row.product_path || row.name || row.code || "")}
          loading={false} error={error} empty={t("category.noProducts")}
          pagination={{ page, pageSize: PAGE_SIZE, total, onChange: (nextPage) => setPage(nextPage) }}
          columns={[
            { key: "product", title: t("market.identifier"), render: (_, row) => {
              const ref = String(row.name || row.code || "");
              return <button type="button" className="tr-table-link" onClick={() => instance.open("product-detail", {
                productName: ref,
                productTitle: String(row.desc || row.name || row.code || ref),
              })}>{ref || row.product_path || "—"}</button>;
            } },
            { key: "exchange", title: t("market.exchange"), dataIndex: "exchange", responsive: ["md"] },
            { key: "description", title: t("market.description"), dataIndex: "desc", responsive: ["md"] },
            { key: "sources", title: t("category.productSources"), responsive: ["lg"], render: (_, row) =>
              (Array.isArray(row.source_ids) ? row.source_ids : []).join(" · ") || "—" },
          ]} />
      </Spin>
    </section>
  </section>;
}
