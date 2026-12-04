import React, { useEffect, useId, useRef, useState } from "react";
import { Segmented } from "antd";
import Form from "@rjsf/antd";
import validator from "./validator.ts";
import type { RJSFSchema } from "@rjsf/utils";
import { NO_DEFAULTS } from "./form-options.ts";
import { useTranslation } from "react-i18next";
import { FactorPicker } from "../components/library-picker.tsx";
import { ProductGroupPicker } from "../components/product-group-picker.tsx";
import { ProductPathPicker } from "../components/product-path-picker.tsx";
import { parseDraft, readPath, writePath, type JSONObject } from "./draft.ts";
import { attachFrozenFactors } from "./strategies.ts";
import { productScopeFor, setProductGroupReference, setProductPaths, type ProductScopeMode } from "./product-scope.ts";

export function TestInputs({ analysis, text, onChange, schema, defaults, scopeKey = "", rootLevel = false }: { schema?: JSONObject; defaults?: JSONObject; analysis: string; text: string; onChange: (text: string) => void; scopeKey?: string; rootLevel?:boolean }): React.ReactElement {
  const { t } = useTranslation();
  const id = useId();
  const [mode, setMode] = useState<ProductScopeMode | undefined>();
  const [treeOpen, setTreeOpen] = useState(false);
  useEffect(() => { setMode(undefined); setTreeOpen(false); }, [analysis, scopeKey]);
  const latest = useRef(text); latest.current = text;
  const value = parseDraft(text).value;
  const group = (readPath(value, ["analyses", "ic", "configuration_groups"]) as JSONObject[] | undefined)?.[0];
  const settings = ["analyses", analysis, "execution", "settings"];
  const factorRef = analysis === "ic" ? group?.factor_ref : readPath(value, [...settings, "factor_ref"]);
  const scope = productScopeFor(value || {}, analysis);
  const productRef = scope.ref;
  const scopeMode = mode || scope.mode;
  const inputValues=rootLevel ? readPath(value,["analyses",analysis]) as JSONObject|undefined : group;
  const update = (patch: JSONObject, next = latest.current): string => {
    if(rootLevel){for(const [key,item] of Object.entries(patch))next=writePath(next,["analyses",analysis,key],item);return next;}
    if (analysis === "ic") return writePath(next, ["analyses", "ic", "configuration_groups"], [{ config_group_id: "ic-1", ...defaults, ...group, ...patch }]);
    for (const [key, item] of Object.entries(patch)) next = writePath(next, [...settings, key], item);
    return next;
  };
  return <div className="tr-config-field-editor">{!rootLevel ? <><div className="tr-config-setting-row"><label>{t("catalog.factors")}</label><div className="tr-config-setting-control"><FactorPicker value={typeof factorRef === "string" ? factorRef : undefined} onSelect={(factor) => {
    const next = attachFrozenFactors(latest.current, [factor]);
    onChange(update(analysis === "ic" ? { factor_ref: factor.ref } : { factor_ref: factor.ref, factor_alias: factor.alias, factor_family_alias: readPath(factor, ["identity", "family_alias"]) || factor.factor_family_alias }, next));
  }} /></div></div>
  <div className="tr-config-setting-row"><label>{t("productSelection.scope")}</label><div className="tr-config-setting-control">
    <Segmented size="small" value={scopeMode} options={[
      { label: t("productSelection.savedGroup"), value: "group" },
      { label: t("productSelection.paths"), value: "paths" },
    ]} onChange={selected => { const next = selected as ProductScopeMode; setMode(next); setTreeOpen(next === "paths"); }} />
    {scopeMode === "group" ? <ProductGroupPicker label={t("productSelection.savedGroup")}
      value={productRef || undefined} scopeKey={`${scopeKey}:${analysis}`}
      onChange={ref => { setMode("group"); onChange(setProductGroupReference(latest.current, analysis, ref, defaults)); }} /> :
      <ProductPathPicker label={t("productSelection.paths")} value={scope.paths.join("\n")}
        treeOpen={treeOpen} onTreeOpenChange={setTreeOpen}
        onChange={paths => onChange(setProductPaths(latest.current, analysis, paths.split(/\r?\n/), defaults))} />}
  </div></div>
  </> : null}
  {(analysis === "ic" || rootLevel) && schema ? Object.entries(schema.properties as Record<string, JSONObject> || {}).map(([key, field]) => {
    const current = (inputValues || defaults || {})[key];
    return <div className="tr-config-setting-row" key={key}><label htmlFor={`tr-input-${id}-${key}${key === "horizon" ? "_sampling" : ""}`}>{String(field.title || key)}</label><div className="tr-config-setting-control"><Form idPrefix={`tr-input-${id}-${key}`} schema={field as RJSFSchema} formData={current}
      validator={validator} experimental_defaultFormStateBehavior={NO_DEFAULTS} uiSchema={{ "ui:label": false, "ui:title": "", "ui:description": "", "ui:options": { expandable: false }, "ui:submitButtonOptions": { norender: true } }}
      onChange={(event) => { let value = event.formData; if (key === "horizon" && value?.sampling === "scale_aware") value = { sampling: "scale_aware" }; if (JSON.stringify(value) !== JSON.stringify(current)) onChange(update({ [key]: value })); }}><span /></Form></div></div>;
  }) : null}
</div>;
}
