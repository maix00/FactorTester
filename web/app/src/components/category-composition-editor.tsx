import React, { useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Form, Select } from "antd";
import { useTranslation } from "react-i18next";
import { request } from "../configuration/api.ts";
import {
  canCreateCategoryComposition,
  categoryCompositionOptions,
  hasCategoryComposition,
  type CategoryDefinition,
} from "../category-composition.ts";
import { useCompactLayout } from "../configuration/layout.ts";
import { notify } from "../notifications/core.ts";
import { DetailsCancelButton, DetailsPanel } from "./details-panel.tsx";

type Category = CategoryDefinition & Record<string, unknown>;

export function CategoryCompositionEditor({ onSaved, onCancel }: {
  onSaved: (value: Category) => void;
  onCancel: () => void;
}): React.ReactElement {
  const { t } = useTranslation();
  const mobile = useCompactLayout();
  const [categories, setCategories] = useState<Category[]>([]);
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const mutation = useRef(false);
  const options = useMemo(() => categoryCompositionOptions(categories), [categories]);
  const canSave = canCreateCategoryComposition(categories, [first, second]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    void request("/api/product-library/categories", { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        if (!Array.isArray(result.categories)) throw new Error(t("category.loadFailed"));
        setCategories(result.categories);
      })
      .catch((reason) => {
        if (!controller.signal.aborted) {
          setError(reason instanceof Error ? reason.message : String(reason));
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [t]);

  const save = async (): Promise<void> => {
    if (mutation.current || !canSave) return;
    mutation.current = true;
    setBusy(true);
    setError("");
    try {
      const result = await request("/api/product-library/categories/composite", {
        method: "POST",
        body: JSON.stringify({ category_ids: [first, second] }),
      });
      const category = result.category as Category | undefined;
      if (!category?.id) throw new Error(t("category.invalidCompositionResponse"));
      notify({ code: "category.compose.success", type: "success", message: t("operations.saved") });
      onSaved(category);
    } catch (reason) {
      const message = reason instanceof Error ? reason.message : String(reason);
      setError(message);
      notify({ code: "category.compose.failed", type: "error", message: t("operations.saveFailed"), description: message });
    } finally {
      mutation.current = false;
      setBusy(false);
    }
  };

  const content = <div className="tr-library-create">
    {error ? <Alert type="error" message={error} showIcon /> : null}
    {!loading && options.length < 2 ? <Alert type="info" message={t("category.compositionNeedsTwo")} showIcon /> : null}
    <Form layout="vertical" requiredMark={false}>
      <Form.Item label={t("category.firstParent")}>
        <Select
          aria-label={t("category.firstParent")}
          showSearch
          optionFilterProp="label"
          loading={loading}
          disabled={loading || busy || !!error}
          value={first || undefined}
          options={options.filter(option => option.value !== second)}
          onChange={value => { setFirst(value); if (value === second) setSecond(""); }}
        />
      </Form.Item>
      <Form.Item label={t("category.secondParent")}>
        <Select
          aria-label={t("category.secondParent")}
          showSearch
          optionFilterProp="label"
          loading={loading}
          disabled={loading || busy || !!error || !first}
          value={second || undefined}
          options={options.filter(option => option.value !== first)}
          onChange={setSecond}
        />
      </Form.Item>
      {hasCategoryComposition(categories, [first, second])
        ? <Alert type="info" message={t("category.compositionExists")} showIcon />
        : null}
      <div className="tr-inline-actions">
        <Button type="primary" loading={busy} disabled={loading || !!error || !canSave} onClick={() => void save()}>
          {t("category.compose")}
        </Button>
        <DetailsCancelButton disabled={busy} closePanel={mobile} onCancel={onCancel} />
      </div>
    </Form>
  </div>;

  return mobile
    ? <DetailsPanel title={t("category.compose")} onClose={onCancel}>{content}</DetailsPanel>
    : content;
}
