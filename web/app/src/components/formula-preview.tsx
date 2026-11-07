import React, { useEffect, useState } from "react";
import { Alert, Segmented, Spin } from "antd";
import { useTranslation } from "react-i18next";
import type { JSONObject } from "../configuration/draft.ts";
import { request } from "../configuration/api.ts";
import { formulaPreviewPayload, scheduleFormulaPreview, type FormulaPreviewState } from "../formula-preview.ts";
import { Formula } from "./formula.tsx";

type PreviewMode = "parameters" | "values";

export function FactorFormulaPreview({ factor, values }: { factor: JSONObject; values: JSONObject }): React.ReactElement {
  const { t } = useTranslation();
  const [mode, setMode] = useState<PreviewMode>("parameters");
  const [preview, setPreview] = useState<{ key: string; state: FormulaPreviewState } | null>(null);
  const template = String(factor.math_expr || factor.formula || factor.latex || "");
  const valuesJSON = JSON.stringify(values);
  const previewKey = JSON.stringify([
    factor.source || factor.factor_kind || "",
    factor.factor_owner_ref || factor.owner_username || "",
    factor.factor_family_alias || factor.family_alias || "",
    factor.family_formula_fingerprint || "",
    valuesJSON,
  ]);

  useEffect(() => {
    if (mode !== "values" || !template) return;
    const parameterValues = JSON.parse(valuesJSON) as JSONObject;
    return scheduleFormulaPreview(
      factor,
      parameterValues,
      async (payload, signal) => {
        const result = await request("/api/factor-library/families/formula-preview", {
          method: "POST",
          body: JSON.stringify(payload),
          signal,
        });
        return String(result.latex || "");
      },
      (state) => setPreview({ key: previewKey, state }),
    );
  }, [factor, mode, previewKey, template, valuesJSON]);

  const current = preview?.key === previewKey ? preview.state : { status: "loading" as const };
  return <section className="tr-factor-formula-preview" aria-label={t("library.formula")}>
    <Segmented
      aria-label={t("library.formula")}
      value={mode}
      onChange={(value) => setMode(value as PreviewMode)}
      options={[
        { value: "parameters", label: t("editor.formulaParameters") },
        { value: "values", label: t("editor.formulaValues") },
      ]}
    />
    {mode === "parameters" ? <Formula latex={template} />
      : current.status === "ready" ? <Formula latex={current.latex} />
        : current.status === "error" ? <Alert type="error" showIcon message={t("editor.formulaPreviewFailed")} />
          : <div className="tr-factor-formula-preview-loading"><Spin size="small" /></div>}
  </section>;
}
