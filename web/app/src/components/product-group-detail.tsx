import React, { useEffect, useMemo, useState } from "react";
import { Input, Select, Spin, Tag } from "antd";
import { useTranslation } from "react-i18next";
import { usePageInstance } from "../page-instance.ts";
import { request } from "../configuration/api.ts";
import { TRDataTable } from "./data-table.tsx";
import { ProductDefinitionDetail } from "./product-definition-detail.tsx";

type Row = Record<string, any>;
const PAGE_SIZE = 25;

function groupSources(value: Row): string[] {
  const paths = Array.isArray(value.path_sources) ? value.path_sources : [];
  return [...new Set(paths.flatMap((item: Row) =>
    Array.isArray(item?.source_ids) ? item.source_ids : [],
  ).map((item) => String(item || "").trim()).filter(Boolean))].sort();
}

export function ProductGroupDetail({ value }: { value: Row }): React.ReactElement {
  const { t } = useTranslation(), instance = usePageInstance();
  const ref = String(value.group_ref || value.ref || value.id || "");
  const sources = useMemo(() => groupSources(value), [value]);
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
    if (!ref) {
      setRows([]);
      setTotal(0);
      return;
    }
    const controller = new AbortController();
    const params = new URLSearchParams({
      group_ref: ref,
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
          throw new Error(t("productGroup.invalidProductsResponse"));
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
  }, [ref, page, query, sourceId, t]);

  return <section className="tr-product-group-detail">
    <ProductDefinitionDetail value={value} showCount={false} />
    <section className="tr-product-group-members" aria-label={t("productGroup.members")}>
      <header className="tr-product-group-members-header">
        <h3>{t("productGroup.members")}</h3>
        <Tag>{t("productGroup.memberCount", { count: total })}</Tag>
      </header>
      <div className="tr-library-filters">
        <Input.Search allowClear aria-label={t("productGroup.searchMembers")} placeholder={t("productGroup.searchMembers")}
          value={search} onChange={(event) => setSearch(event.target.value)} onSearch={(next) => setSearch(next)} />
        {sources.length > 1 ? <Select allowClear aria-label={t("productGroup.filterBundle")} placeholder={t("productGroup.filterBundle")}
          value={sourceId} options={sources.map((source) => ({ value: source, label: `${t("bundleName")}: ${source}` }))}
          onChange={(next) => { setSourceId(next); setPage(1); }} /> : null}
      </div>
      <Spin spinning={loading}>
        <TRDataTable<Row> rows={rows} rowKey={(row) => String(row.product_path || row.name || row.code || "")}
          loading={false} error={error} empty={t("productGroup.noMembers")}
          pagination={{ page, pageSize: PAGE_SIZE, total, onChange: (nextPage) => setPage(nextPage) }}
          columns={[
            { key: "product", title: t("market.identifier"), render: (_, row) => {
              const product = String(row.name || row.code || "");
              return <button type="button" className="tr-table-link" onClick={() => instance.open("product-detail", {
                productName: product,
                productTitle: String(row.desc || row.name || row.code || product),
              })}>{product || row.product_path || "—"}</button>;
            } },
            { key: "exchange", title: t("market.exchange"), dataIndex: "exchange", responsive: ["md"] },
            { key: "description", title: t("market.description"), dataIndex: "desc", responsive: ["md"] },
            { key: "sources", title: t("productGroup.productSources"), responsive: ["lg"], render: (_, row) =>
              (Array.isArray(row.source_ids) ? row.source_ids : []).join(" · ") || "—" },
          ]} />
      </Spin>
    </section>
  </section>;
}
