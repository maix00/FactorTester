import { parseDraft, readPath, writePath, type JSONObject } from "./draft.ts";

export type ProductScopeMode = "group" | "paths";
export type ProductScope = { ref: string; mode: ProductScopeMode; paths: string[] };

function selectionIndex(value: unknown): Record<string, JSONObject> {
  if (Array.isArray(value)) {
    return Object.fromEntries(value.flatMap((item) => {
      if (!item || typeof item !== "object" || Array.isArray(item)) return [];
      const row = item as JSONObject;
      const ref = String(row.product_path_selection_id || row.selection_id || row.id || "").trim();
      return ref ? [[ref, row]] : [];
    }));
  }
  if (value && typeof value === "object") return value as Record<string, JSONObject>;
  return {};
}

function currentReference(value: JSONObject, analysis: string): string {
  if (analysis === "ic") {
    const groups = readPath(value, ["analyses", "ic", "configuration_groups"]);
    const group = Array.isArray(groups) ? groups[0] as JSONObject | undefined : undefined;
    return String(group?.product_scope_ref || "").trim();
  }
  return String(
    readPath(value, ["analyses", analysis, "execution", "settings", "product_path_selection_id"])
      || readPath(value, ["analyses", analysis, "product_path_selection_id"])
      || "",
  ).trim();
}

export function productScopeFor(value: JSONObject, analysis: string): ProductScope {
  const ref = currentReference(value, analysis);
  const selection = selectionIndex(readPath(value, ["shared", "product_selections"]))[ref];
  const catalogSelection = ref.startsWith("product-group:")
    || selection?.source_type === "user_product_group_template"
    || !!selection?.product_group_template_id
    || !!selection?.product_group_ref;
  const mode: ProductScopeMode = ref && selection && !catalogSelection ? "paths" : "group";
  const paths = Array.isArray(selection?.paths)
    ? selection.paths.map(String)
    : Array.isArray(selection?.selected_paths)
      ? selection.selected_paths.map(String)
      : [];
  return { ref, mode, paths };
}

function withoutPreviousInlineSelection(
  value: JSONObject,
  previousRef: string,
  nextRef: string,
): JSONObject {
  if (!previousRef.startsWith("inline:") || previousRef === nextRef) return value;
  const next = structuredClone(value);
  const shared = (next.shared && typeof next.shared === "object" ? next.shared : {}) as JSONObject;
  const selections = selectionIndex(shared.product_selections);
  delete selections[previousRef];
  if (Object.keys(selections).length) shared.product_selections = selections;
  else delete shared.product_selections;
  next.shared = shared;
  return next;
}

function writeReference(
  text: string,
  analysis: string,
  ref: string,
  defaults?: JSONObject,
): string {
  let value = parseDraft(text).value;
  if (!value) throw new Error("objectRequired");
  const previous = currentReference(value, analysis);
  value = withoutPreviousInlineSelection(value, previous, ref);

  if (analysis === "ic") {
    const path = ["analyses", "ic", "configuration_groups"];
    const groups = readPath(value, path);
    const existing = Array.isArray(groups) ? groups as JSONObject[] : [];
    const first = existing[0] || {};
    const next: JSONObject = {
      config_group_id: first.config_group_id || "ic-1",
      ...(defaults || {}),
      ...first,
    };
    if (ref) next.product_scope_ref = ref;
    else delete next.product_scope_ref;
    return writePath(JSON.stringify(value), path, [next, ...existing.slice(1)]);
  }

  let next = writePath(JSON.stringify(value), ["analyses", analysis, "product_path_selection_id"], ref || undefined);
  next = writePath(next, ["analyses", analysis, "execution", "settings", "product_path_selection_id"], ref || undefined);
  return next;
}

export function setProductGroupReference(
  text: string,
  analysis: string,
  ref: string,
  defaults?: JSONObject,
): string {
  return writeReference(text, analysis, ref.trim(), defaults);
}

export function setProductPaths(
  text: string,
  analysis: string,
  paths: readonly string[],
  defaults?: JSONObject,
  createRef: () => string = () => `inline:${globalThis.crypto.randomUUID()}`,
): string {
  const parsed = parseDraft(text);
  if (!parsed.value) throw new Error(parsed.error);
  const normalized = [...new Set(paths.map((path) => path.trim()).filter(Boolean))];
  const current = productScopeFor(parsed.value, analysis);
  const ref = normalized.length
    ? current.mode === "paths" && current.ref ? current.ref : createRef()
    : "";
  let next = writeReference(text, analysis, ref, defaults);
  const selectionPath = ["shared", "product_selections"];
  const nextValue = parseDraft(next).value!;
  const selections = selectionIndex(readPath(nextValue, selectionPath));
  if (ref) {
    selections[ref] = {
      id: ref,
      product_path_selection_id: ref,
      label: "Selected product paths",
      paths: normalized,
      selected_paths: normalized,
      source_type: "manual_selection",
      source_key: ref,
    };
  }
  return writePath(next, selectionPath, Object.keys(selections).length ? selections : undefined);
}

