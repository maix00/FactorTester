import { parseDraft, readPath, writePath } from "./draft.ts";
import { appendStrategy, strategyDefaults, type StrategyChoice } from "./strategies.ts";

/** Add the selected native strategy revision to a new Test workspace. */
export function seedStrategyTestPlan(text: string, template: StrategyChoice): string | null {
  const plan = parseDraft(text).value;
  const path = ["run_spec", "configuration"];
  const configuration = readPath(plan, path);
  const analyses = readPath(configuration, ["analyses"]);
  if (!template.template_ref || !template.revision_ref || !configuration
      || !analyses || typeof analyses !== "object" || Array.isArray(analyses)
      || Object.keys(analyses).length) return null;
  const configurationText = appendStrategy(JSON.stringify(configuration), template, strategyDefaults(template), "TR-01", []);
  let seeded = writePath(text, path, parseDraft(configurationText).value);
  seeded = writePath(seeded, ["run_spec", "analyses"], ["backtest"]);
  return writePath(seeded, ["run_spec", "output_requests"], []);
}
