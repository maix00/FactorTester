import { parseDraft, readPath, writePath, type JSONObject } from "./draft.ts";

/** Seed a new factor test only when its frozen factor is already in shared inputs. */
export function seedFactorTestPlan(text: string, factorRef: string, defaults: JSONObject = {}): string | null {
  const plan = parseDraft(text).value;
  const configuration = readPath(plan, ["run_spec", "configuration"]);
  if (!factorRef || !configuration || typeof configuration !== "object" || Array.isArray(configuration)) return null;
  const shared = (configuration as JSONObject).shared;
  const factors = shared && typeof shared === "object" && !Array.isArray(shared)
    ? (shared as JSONObject).factors
    : undefined;
  if (!Array.isArray(factors) || !factors.some((factor: JSONObject) => factor.ref === factorRef)) return null;
  const analyses = (configuration as JSONObject).analyses;
  if (analyses && typeof analyses === "object" && !Array.isArray(analyses) && Object.keys(analyses).length) return null;

  let seeded = writePath(text, ["run_spec", "analyses"], ["ic"]);
  seeded = writePath(seeded, ["run_spec", "output_requests"], []);
  seeded = writePath(seeded, ["run_spec", "configuration", "analyses", "ic"], {
    schema_version: 2,
    configuration_groups: [{
      config_group_id: "factor-test",
      ...defaults,
      factor_ref: factorRef,
    }],
  });
  return seeded;
}
