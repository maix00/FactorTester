import React, { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Collapse, Input, List, Select, Spin, Tag, Typography } from "antd";
import { useTranslation } from "react-i18next";
import { usePageInstance } from "../page-instance.ts";
import { request } from "../configuration/api.ts";
import { TRDataTable } from "./data-table.tsx";
import { ProductDefinitionDetail } from "./product-definition-detail.tsx";

type Row = Record<string, any>;
const PAGE_SIZE = 25;
const REVISION_PAGE_SIZE = 20;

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
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyRows, setHistoryRows] = useState<Row[]>([]);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [historyHasMore, setHistoryHasMore] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [selectedRevision, setSelectedRevision] = useState("");
  const [snapshot, setSnapshot] = useState<Row | null>(null);
  const [snapshotLoading, setSnapshotLoading] = useState(false);
  const historyController = useRef<AbortController | null>(null);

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

  useEffect(() => {
    if (!historyOpen || !ref) return;
    const controller = new AbortController();
    historyController.current = controller;
    setHistoryRows([]);
    setHistoryOffset(0);
    setHistoryHasMore(false);
    setHistoryError("");
    setSelectedRevision("");
    setSnapshot(null);
    setHistoryLoading(true);
    const params = new URLSearchParams({ offset: "0", limit: String(REVISION_PAGE_SIZE) });
    void request(`/api/product-library/product-groups/${encodeURIComponent(ref)}/revisions?${params}`, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        const next = Array.isArray(result.revisions) ? result.revisions : [];
        setHistoryRows(next);
        setHistoryOffset(next.length);
        setHistoryHasMore(result.has_more === true);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setHistoryError(reason instanceof Error ? reason.message : String(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setHistoryLoading(false);
      });
    return () => {
      controller.abort();
      if (historyController.current === controller) historyController.current = null;
    };
  }, [historyOpen, ref]);

  useEffect(() => {
    if (!ref || !selectedRevision) return;
    const controller = new AbortController();
    setSnapshot(null);
    setHistoryError("");
    setSnapshotLoading(true);
    void request(
      `/api/product-library/product-groups/${encodeURIComponent(ref)}/revisions/${encodeURIComponent(selectedRevision)}`,
      { signal: controller.signal },
    )
      .then((result) => {
        if (!controller.signal.aborted) setSnapshot(result);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) setHistoryError(reason instanceof Error ? reason.message : String(reason));
      })
      .finally(() => {
        if (!controller.signal.aborted) setSnapshotLoading(false);
      });
    return () => controller.abort();
  }, [ref, selectedRevision]);

  const loadMoreRevisions = async () => {
    const controller = historyController.current;
    if (!controller || historyLoading || !historyHasMore) return;
    setHistoryLoading(true);
    setHistoryError("");
    const params = new URLSearchParams({ offset: String(historyOffset), limit: String(REVISION_PAGE_SIZE) });
    try {
      const result = await request(
        `/api/product-library/product-groups/${encodeURIComponent(ref)}/revisions?${params}`,
        { signal: controller.signal },
      );
      if (controller.signal.aborted) return;
      const next = Array.isArray(result.revisions) ? result.revisions : [];
      setHistoryRows((current) => [...current, ...next]);
      setHistoryOffset((current) => current + next.length);
      setHistoryHasMore(result.has_more === true);
    } catch (reason) {
      if (!controller.signal.aborted) setHistoryError(reason instanceof Error ? reason.message : String(reason));
    } finally {
      if (!controller.signal.aborted) setHistoryLoading(false);
    }
  };

  const history = <div className="tr-product-group-history-content">
    {historyError ? <Alert type="error" showIcon message={historyError} /> : null}
    {!historyLoading && !historyRows.length && !historyError
      ? <Typography.Text type="secondary">{t("productGroup.noVersions")}</Typography.Text>
      : null}
    {historyRows.length ? <List<Row>
      size="small"
      dataSource={historyRows}
      renderItem={(revision) => <List.Item
        actions={[
          <Button key="view" type="link" size="small" onClick={() => setSelectedRevision(String(revision.revision_ref || ""))}>
            {t("productGroup.viewVersion")}
          </Button>,
        ]}
      >
        <List.Item.Meta
          title={<span className="tr-product-group-version-title">
            <span>{new Date(Number(revision.created_at || 0) * 1000).toLocaleString()}</span>
            {String(revision.revision_ref || "") === String(value.current_revision_ref || "")
              ? <Tag color="blue">{t("productGroup.currentVersion")}</Tag> : null}
          </span>}
          description={revision.revision_number ? t("productGroup.versionNumber", { number: revision.revision_number }) : String(revision.revision_ref || "")}
        />
      </List.Item>}
    /> : null}
    {historyHasMore ? <Button size="small" loading={historyLoading} onClick={() => void loadMoreRevisions()}>
      {t("productGroup.loadMoreVersions")}
    </Button> : null}
    {snapshot ? <section className="tr-product-group-version-snapshot">
      <div className="tr-product-group-version-heading">
        <Typography.Text strong>{t("productGroup.versionSnapshot")}</Typography.Text>
        <Typography.Text type="secondary">{String(snapshot.revision_manifest?.revision_ref || "")}</Typography.Text>
      </div>
      <ProductDefinitionDetail
        value={{ ...snapshot.object_definition, paths: snapshot.object_definition?.selection_paths || snapshot.object_definition?.paths || [] }}
        showOwner={false}
        showCount={false}
      />
    </section> : null}
    {snapshotLoading ? <Spin size="small" /> : null}
  </div>;

  return <section className="tr-product-group-detail">
    <ProductDefinitionDetail value={value} showCount={false} />
    <Collapse
      className="tr-product-group-history"
      activeKey={historyOpen ? ["versions"] : []}
      onChange={(keys) => setHistoryOpen(Array.isArray(keys) ? keys.includes("versions") : keys === "versions")}
      items={[{ key: "versions", label: t("productGroup.versionHistory"), children: history }]}
    />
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
