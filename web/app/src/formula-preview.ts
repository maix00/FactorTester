import type { JSONObject } from "./configuration/draft.ts";

export type FormulaPreviewState =
  | { status: "loading" }
  | { status: "ready"; latex: string }
  | { status: "error" };

export type FormulaPreviewPayload = {
  factor: JSONObject;
  parameter_values: JSONObject;
  include_nested_definitions: false;
};

export function formulaPreviewPayload(
  factor: JSONObject,
  parameterValues: JSONObject,
): FormulaPreviewPayload {
  return {
    factor,
    parameter_values: parameterValues,
    include_nested_definitions: false,
  };
}

/** Debounce one preview and ignore results after the editor moves to new input. */
export function scheduleFormulaPreview(
  factor: JSONObject,
  parameterValues: JSONObject,
  requestPreview: (payload: FormulaPreviewPayload, signal: AbortSignal) => Promise<string>,
  onState: (state: FormulaPreviewState) => void,
  delayMs = 180,
): () => void {
  const controller = new AbortController();
  let active = true;
  const timer = globalThis.setTimeout(() => {
    if (!active) return;
    onState({ status: "loading" });
    void requestPreview(formulaPreviewPayload(factor, parameterValues), controller.signal).then(
      (latex) => {
        if (active && !controller.signal.aborted) onState({ status: "ready", latex });
      },
      () => {
        if (active && !controller.signal.aborted) onState({ status: "error" });
      },
    );
  }, delayMs);
  return () => {
    active = false;
    globalThis.clearTimeout(timer);
    controller.abort();
  };
}
