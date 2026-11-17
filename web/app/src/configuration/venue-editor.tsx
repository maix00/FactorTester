import React, { useId, useState } from "react";
import { Button, Collapse, Empty, Input, InputNumber, Select } from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import Form from "@rjsf/antd";
import type { RJSFSchema } from "@rjsf/utils";
import { useTranslation } from "react-i18next";
import { fieldSchema, readPath, type JSONObject } from "./draft.ts";
import { NO_DEFAULTS } from "./form-options.ts";
import { replaceVenueBalances } from "./venue-draft.ts";
import validator from "./validator.ts";
import "./venue-editor.css";

export type VenueEditorContract = {
  fields: { path: string[]; section: string; visible_if: Record<string, unknown[]> }[];
  sections: { id: string; label: string }[];
};

function records(value: unknown): JSONObject[] {
  return Array.isArray(value) ? value.filter(row => row && typeof row === "object" && !Array.isArray(row)) : [];
}

function object(value: unknown): JSONObject {
  return value && typeof value === "object" && !Array.isArray(value) ? value as JSONObject : {};
}

function venueName(venue: JSONObject): string {
  return String(venue.name || venue.venue_id || "");
}

type Props = {
  analysis: JSONObject;
  schema: JSONObject;
  contract: VenueEditorContract;
  strategyIDs: string[];
  onChange: (analysis: JSONObject) => void;
};

export function VenueEditor({ analysis, schema, contract, strategyIDs, onChange }: Props): React.ReactElement {
  const { t } = useTranslation();
  const [active, setActive] = useState(0);
  const execution = object(analysis.execution);
  const settings = object(execution.settings);
  const venues = records(analysis.venues ?? settings.venues);
  const bindings = records(analysis.strategy_venue_bindings ?? settings.strategy_venue_bindings);
  const index = Math.min(active, venues.length - 1);
  const venue = venues[index];
  const item = object(schema.items);
  const nativeSchema = fieldSchema(item, ["native_config"]);
  const native = object(venue?.native_config);
  const labels = venues.map(venueName);
  const title = (value: string, position: number) => value || t("venueEditor.unnamed", { number: position + 1 });

  // Write a single authoritative copy using the existing draft location.
  const update = (nextVenues: JSONObject[], nextBindings = bindings, nextSettings = { ...settings }): void => {
    const next = { ...analysis };
    for (const [key, value] of [["venues", nextVenues], ["strategy_venue_bindings", nextBindings]] as const) {
      if (analysis[key] !== undefined && analysis[key] !== null) {
        next[key] = value;
        delete nextSettings[key];
      } else {
        nextSettings[key] = value;
      }
    }
    onChange({ ...next, execution: { ...execution, settings: nextSettings } });
  };
  const patch = (value: JSONObject, nameChanged = false): void => {
    const oldName = venueName(venue).trim().toUpperCase();
    const newName = venueName(value).trim().toUpperCase();
    const route = nameChanged && oldName && oldName !== newName
      ? bindings.map(binding => {
          const ids = Array.isArray(binding.venue_ids) ? binding.venue_ids : [];
          return { ...binding, venue_ids: [...new Set(ids.flatMap(id => String(id).toUpperCase() === oldName ? newName ? [newName] : [] : [id]))] };
        })
      : bindings;
    update(venues.map((old, i) => i === index ? value : old), route);
  };
  const configuredNames = labels.map(label => label.trim().toUpperCase()).filter(Boolean);
  const options = [...new Set(configuredNames)].map(name => ({ label: name, value: name }));
  const routes = [...new Set([...strategyIDs, ...bindings.map(row => String(row.strategy_id || "")).filter(Boolean)])];
  const add = () => {
    update([...venues, { name: "", native_config: { fee_model: { type: "unconfigured" } } }]);
    setActive(venues.length);
  };
  const basic = (key: string) => <VenueField key={key} schema={fieldSchema(item, [key])}
    value={venue[key]} onChange={value => patch({ ...venue, [key]: value })} />;

  const changeBalance = (value: string): void => {
    const result = replaceVenueBalances(venues, index, value ? [value] : [], settings);
    update(result.venues, bindings, result.settings);
  };
  const legacyBalance = venue?.starting_balance ?? (venues.length === 1 ? settings.initial_capital_major : undefined);
  const legacyCurrency = venue?.currency || venue?.base_currency || settings.base_currency;
  const balances = venue?.starting_balances ?? (legacyBalance != null && legacyCurrency
    ? [`${legacyBalance} ${legacyCurrency}`] : undefined);
  const updateNative = (path: string[], value: unknown): void => {
    const [key, child] = path;
    if (!child) { patch({ ...venue, native_config: { ...native, [key]: value } }); return; }
    // A change of tagged model invalidates its previous parameters.
    const fields = child === "type" ? {} : {
      type: fieldSchema(nativeSchema, [key, "type"])["x-venue-default"], ...object(native[key]),
    };
    patch({ ...venue, native_config: { ...native, [key]: child === "type" && value === undefined
      ? undefined : { ...fields, [child]: value } } });
  };

  return <div className="tr-venue-editor">
    <div className="tr-venue-toolbar">
      {venues.length ? <Select aria-label={t("venueEditor.venue")} value={index} onChange={setActive}
        options={labels.map((label, i) => ({ label: title(label, i), value: i }))} /> : null}
      <Button type="primary" icon={<PlusOutlined />} onClick={add}>{t("venueEditor.add")}</Button>
      {venue ? <Button danger type="text" icon={<DeleteOutlined />} aria-label={t("venueEditor.remove")} onClick={() => {
        const removed = venueName(venue).trim().toUpperCase();
        const next = venues.filter((_, i) => i !== index);
        update(next, bindings.map(binding => ({ ...binding, venue_ids: Array.isArray(binding.venue_ids)
          ? binding.venue_ids.filter(id => String(id).toUpperCase() !== removed) : [] })));
        setActive(Math.max(0, index - 1));
      }} /> : null}
    </div>
    {!venue ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t("venueEditor.empty")} /> : <>
      <div className="tr-venue-fields">
        <VenueNameField key={`${index}:${venueName(venue)}`} value={venueName(venue)}
          label={String(fieldSchema(item, ["name"]).title || t("venueEditor.venue"))}
          valid={name => !labels.some((label, i) => i !== index && label.trim().toUpperCase() === name)}
          onChange={name => { const next = { ...venue, name }; delete (next as JSONObject).venue_id; patch(next, true); }} />
        {["account_type", "oms_type"].map(basic)}
        <VenueBalanceField key={`${index}:${JSON.stringify(balances)}`}
          label={String(fieldSchema(item, ["starting_balances"]).title)}
          value={Array.isArray(balances) ? balances.join(" / ") : ""}
          onChange={changeBalance} />
      </div>
      <Collapse key={index} destroyOnHidden items={contract.sections.map(section => ({
        key: section.id, label: section.label,
        children: <div className="tr-venue-fields">{contract.fields
          .filter(field => field.section === section.id && Object.entries(field.visible_if).every(([path, values]) => values.includes(readPath(native, path.split(".")))))
          .map(({ path }) => <VenueField key={path.join(".")} schema={fieldSchema(nativeSchema, path)}
            value={readPath(native, path)} onChange={value => updateNative(path, value)} />)}</div>,
      }))} />
    </>}
    {routes.length ? <section className="tr-venue-routes">
      <h3>{t("venueEditor.routes")}</h3>
      {routes.map(id => {
        const binding = bindings.find(row => row.strategy_id === id);
        const value = Array.isArray(binding?.venue_ids) ? [...new Set(binding.venue_ids.map(name => String(name).toUpperCase()))] : [];
        const available = [...options, ...value.filter(name => !configuredNames.includes(name)).map(name => ({ value: name, label: name }))];
        return <label className="tr-venue-field" key={id}>
          <span>{id}</span>
          <Select mode="multiple" aria-label={t("venueEditor.routeFor", { strategy: id })} value={value} options={available}
            onChange={venue_ids => update(venues, [...bindings.filter(row => row.strategy_id !== id),
              ...(venue_ids.length ? [{ ...binding, strategy_id: id, venue_ids }] : [])])} />
        </label>;
      })}
    </section> : null}
  </div>;
}

function VenueBalanceField({ value, label, onChange }: {
  value: string;
  label: string;
  onChange: (value: string) => void;
}): React.ReactElement {
  const id = useId();
  return <div className="tr-venue-field">
    <label htmlFor={id}>{label}</label>
    <Input id={id} defaultValue={value} placeholder="1000000 CNY"
      onPressEnter={event => event.currentTarget.blur()}
      onBlur={event => {
        const balance = event.target.value.trim();
        if (balance !== value) onChange(balance);
      }} />
  </div>;
}

function VenueNameField({ value, label, valid, onChange }: {
  value: string;
  label: string;
  valid: (name: string) => boolean;
  onChange: (name: string) => void;
}): React.ReactElement {
  const id = useId();
  const { t } = useTranslation();
  const [draft, setDraft] = useState(value);
  const proposed = draft.trim().toUpperCase();
  const duplicate = !!proposed && !valid(proposed);
  const confirm = (): void => { if (proposed && !duplicate && proposed !== value) onChange(proposed); };
  return <div className="tr-venue-field">
    <label htmlFor={id}>{label}</label>
    <div>
      <Input id={id} value={draft} status={duplicate ? "error" : undefined}
        aria-invalid={duplicate || undefined} aria-describedby={duplicate ? `${id}-error` : undefined}
        onChange={event => setDraft(event.target.value)} onBlur={confirm} onPressEnter={confirm} />
      {duplicate ? <small id={`${id}-error`} role="alert">{t("venueEditor.duplicate")}</small> : null}
    </div>
  </div>;
}

function VenueField({ schema, value, onChange }: {
  schema: JSONObject;
  value: unknown;
  onChange: (value: unknown) => void;
}): React.ReactElement {
  const id = useId();
  const { t } = useTranslation();
  const field = Array.isArray(schema.anyOf) ? object(schema.anyOf[0]) : schema;
  const type = field.type;
  const suggested = schema["x-venue-default"];
  const placeholder = suggested == null ? undefined : typeof suggested === "boolean"
    ? t(suggested ? "venueEditor.enabled" : "venueEditor.disabled") : String(suggested);
  const label = String(schema.title || "");
  const options = records(schema.oneOf);
  let control: React.ReactNode;
  if (options.length) {
    control = <Select id={id} allowClear placeholder={placeholder} value={typeof value === "string" ? value : undefined}
      options={options.map(item => ({ value: String(item.const), label: String(item.title) }))} onChange={onChange} />;
  } else if (type === "boolean") {
    control = <Select id={id} value={typeof value === "boolean" ? String(value) : undefined} allowClear placeholder={placeholder}
      options={[{ value: "true", label: t("venueEditor.enabled") }, { value: "false", label: t("venueEditor.disabled") }]}
      onChange={next => onChange(next === undefined ? undefined : next === "true")} />;
  } else if (type === "integer" || type === "number") {
    control = <InputNumber id={id} value={typeof value === "number" ? value : null} placeholder={placeholder}
      min={typeof field.minimum === "number" ? field.minimum : undefined}
      max={typeof field.maximum === "number" ? field.maximum : undefined}
      precision={type === "integer" ? 0 : undefined} onChange={next => onChange(next ?? undefined)} />;
  } else if (type === "array" || type === "object") {
    control = <Form idPrefix={id} schema={field as RJSFSchema} validator={validator} formData={value ?? undefined}
      experimental_defaultFormStateBehavior={NO_DEFAULTS}
      uiSchema={{ "ui:title": "", "ui:label": false, "ui:submitButtonOptions": { norender: true } }}
      onChange={event => onChange(event.formData)}><span /></Form>;
  } else {
    control = <Input id={id} placeholder={placeholder} value={typeof value === "string" || typeof value === "number" ? String(value) : ""}
      onChange={event => onChange(event.target.value || undefined)} />;
  }
  return <div className="tr-venue-field"><label htmlFor={id}>{label}</label>{control}</div>;
}
