import React, { useMemo, useState } from "react";
import { Button, Collapse, Segmented, Select, Tabs } from "antd";
import type { TableProps } from "antd";
import { useTranslation } from "react-i18next";
import { TRDataTable } from "../components/data-table.tsx";
import { DetailsPanel } from "../components/details-panel.tsx";
import { PropertyGroups } from "../components/property-groups.tsx";
import { ResultView } from "../components/result-view.tsx";
import { analysisNumber, correlationColumn, factorTypeRanking, factorTypeResult, type AnalysisRow } from "./factor-type.ts";
import "./factor-type.css";

type Result = NonNullable<ReturnType<typeof factorTypeResult>>;
type Columns = TableProps<AnalysisRow>["columns"];

function Table({ rows, columns }: { rows: AnalysisRow[]; columns: Columns }): React.ReactElement {
  const [pagination, setPagination] = useState({ page: 1, pageSize: 20 });
  const { pageSize } = pagination;
  const page = Math.min(pagination.page, Math.max(1, Math.ceil(rows.length / pageSize)));
  const offset = (page - 1) * pageSize;
  const visible = rows.slice(offset, offset + pageSize).map((row, index) => ({ ...row, rowIndex: offset + index }));
  return <TRDataTable<AnalysisRow> rows={visible} rowKey="rowIndex" columns={columns}
    pagination={{ page, pageSize, total: rows.length, hideOnSinglePage: true,
      onChange: (next, size) => setPagination({ page: size === pageSize ? next : 1, pageSize: size }) }} />;
}

function NumberColumn(title: string, key: string, digits: number): NonNullable<Columns>[number] {
  return { title, key, dataIndex: key, align: "right", render: value => analysisNumber(value, digits) };
}

function CorrelationValue({ value }: { value: unknown }): React.ReactElement {
  const finite = typeof value === "number" && Number.isFinite(value);
  return <span className="tr-factor-type-correlation">
    {finite ? <span className="tr-factor-type-track" aria-hidden="true">
      <span className="tr-factor-type-bar" data-negative={value < 0}
        style={{ inlineSize: `${Math.min(Math.abs(value), 1) * 50}%` }} />
    </span> : <span aria-hidden="true" />}
    <span>{analysisNumber(value, 4)}</span>
  </span>;
}

function References({ rows }: { rows: AnalysisRow[] }): React.ReactElement {
  const { t } = useTranslation();
  return <Table rows={rows} columns={[
    { title: t("factorType.reference"), key: "name", render: (_, row) => String(row.name || row.key || "—") },
    { title: t("factorType.category"), dataIndex: "category_label", render: value => String(value || "—") },
    NumberColumn(t("factorType.correlation"), "correlation", 4),
    { ...NumberColumn(t("factorType.pValue"), "p_value", 4),
      render: value => typeof value === "number" && value > 0 && value < 0.0001
        ? value.toExponential(2) : analysisNumber(value, 4) },
    NumberColumn(t("factorType.observations"), "valid_periods", 0),
    { title: t("jobs.status"), key: "status", render: (_, row) => row.reason
      ? t(`factorType.reasons.${row.reason}`, { defaultValue: String(row.reason) })
      : row.insufficient_data ? t("factorType.insufficient") : "—" },
  ]} />;
}

function ProductResults({ result }: { result: Result }): React.ReactElement {
  const { t } = useTranslation();
  const [view, setView] = useState("profiles");
  const [selection, setSelection] = useState<AnalysisRow | null>(null);
  const [rank, setRank] = useState("");
  const [matrixIndex, setMatrixIndex] = useState(0);
  const ranks = Object.keys(result.rankings);
  const category = ranks.includes(rank) ? rank : ranks[0];
  const matrixProduct = result.matrixProducts[matrixIndex];
  const productColumn = { title: t("factorType.product"), dataIndex: "product",
    render: (value: unknown) => String(value ?? "—") };
  const options = [
    { value: "profiles", label: t("factorType.profiles") },
    ...(ranks.length ? [{ value: "ranking", label: t("factorType.ranking") }] : []),
    ...(result.matrixValues.length ? [{ value: "matrix", label: t("factorType.productCorrelation") }] : []),
  ];

  return <section className="tr-factor-type-products">
    {options.length > 1 ? <div className="tr-factor-type-tools">
      <Segmented size="middle" aria-label={t("factorType.products")} value={view} onChange={setView} options={options} />
      {view === "ranking" ? <Select showSearch aria-label={t("factorType.category")} value={category}
        onChange={setRank} options={ranks.map(value => ({ value, label: value }))} /> : null}
      {view === "matrix" ? <Select showSearch optionFilterProp="label" aria-label={t("factorType.compareWith")}
        value={matrixIndex} onChange={setMatrixIndex}
        options={result.matrixProducts.map((value, index) => ({ value: index, label: String(value) }))} /> : null}
    </div> : null}
    {view === "ranking" ? <Table key={`rank:${category}`} rows={factorTypeRanking(result.rankings[category])} columns={[
      productColumn, NumberColumn(t("factorType.score"), "score", 4),
      NumberColumn(t("factorType.correlation"), "signed_correlation", 4),
    ]} /> : view === "matrix" ? <Table key={`matrix:${matrixIndex}`}
      rows={correlationColumn(result.matrixProducts, result.matrixValues, matrixIndex)} columns={[
        productColumn, NumberColumn(t("factorType.correlatedWith", { product: matrixProduct }), "correlation", 4),
      ]} /> : <Table key="profiles" rows={result.products} columns={[
        { ...productColumn, render: (value, row) => <Button type="link" size="small" onClick={() => setSelection(row)}>{String(value)}</Button> },
        { title: t("factorType.bestMatch"), dataIndex: "best_category", render: value => String(value || "—") },
        { ...NumberColumn(t("factorType.score"), "best_score", 4),
          render: (value, row) => row.best_category ? analysisNumber(value, 4) : "—" },
        NumberColumn(t("factorType.observations"), "count", 0),
        NumberColumn(t("factorType.mean"), "mean", 4), NumberColumn(t("factorType.deviation"), "std", 4),
      ]} />}
    {selection ? <DetailsPanel title={String(selection.product)} onClose={() => setSelection(null)}>
      <PropertyGroups groups={[{ key: "coverage", title: t("factorType.coverage"), items: [
        { key: "start", label: t("factorType.start"), value: selection.start },
        { key: "end", label: t("factorType.end"), value: selection.end },
      ].filter(item => item.value) }]} />
      {Object.keys(selection.category_scores ?? {}).length ? <Table rows={Object.entries(selection.category_scores as AnalysisRow).map(
        ([category, score]) => ({ category, score }),
      )} columns={[
        { title: t("factorType.category"), dataIndex: "category" },
        NumberColumn(t("factorType.score"), "score", 4),
      ]} /> : null}
      {Array.isArray(selection.reference_correlations) && selection.reference_correlations.length
        ? <References rows={factorTypeRanking(selection.reference_correlations)} /> : null}
    </DetailsPanel> : null}
  </section>;
}

export function FactorTypeResults({ value }: { value: unknown }): React.ReactElement {
  const { t } = useTranslation();
  const result = useMemo(() => factorTypeResult(value), [value]);
  if (!result) return <ResultView value={value} />;
  const { best, meta } = result;

  return <section className="tr-factor-type">
    <Tabs className="tr-nautilus-tabs" tabBarGutter={0} destroyOnHidden items={[
      { key: "overview", label: t("factorType.overview"), children: <div className="tr-factor-type-summary">
        <dl className="tr-factor-type-metrics">
          <div className="tr-factor-type-match">
            <dt>{t("factorType.bestMatch")}</dt>
            <dd>{String(best.best_category || "—")}</dd>
            <dd className="tr-factor-type-match-score">
              <span>{t("factorType.correlation")}</span> {analysisNumber(best.best_corr, 4)}
            </dd>
          </div>
          <div>
            <dt>{t("factorType.target")}</dt>
            <dd>{result.target}</dd>
          </div>
          <div>
            <dt>{t("factorType.method")}</dt>
            <dd>{meta.method ? t(`factorType.methods.${meta.method}`, { defaultValue: String(meta.method) }) : "—"}</dd>
          </div>
          <div>
            <dt>{t("factorType.productCount")}</dt>
            <dd>{analysisNumber(meta.product_count, 0)}</dd>
          </div>
        </dl>
        <div className="tr-factor-type-comparison">
          <Table rows={result.categories} columns={[
            { title: t("factorType.category"), dataIndex: "category" },
            { title: t("factorType.correlation"), dataIndex: "correlation", align: "right", width: "55%",
              render: value => <CorrelationValue value={value} /> },
          ]} />
        </div>
        <Collapse size="small" destroyOnHidden items={[{
          key: "details", label: t("factorType.rawDetails"), children: <ResultView value={value} />,
        }]} />
      </div> },
      { key: "references", label: t("factorType.references"), children: <References rows={result.references} /> },
      { key: "products", label: t("factorType.products"), children: <ProductResults result={result} /> },
    ]} />
  </section>;
}
