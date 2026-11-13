import type {BrokerMode} from "./data-source-bridge.ts";

export type TigerCredentialFormValues = Record<string, unknown>;
export type TigerCredential = {tiger_id: string; private_key: string; account: string};

const text = (value: unknown): string => typeof value === "string" ? value : "";
const hasText = (value: unknown): boolean => text(value).trim().length > 0;

/** Existing modes with an empty account field keep their saved credential unchanged. */
export function tigerCredentialModes(
  modes: readonly BrokerMode[],
  values: TigerCredentialFormValues,
  existingModes: ReadonlySet<BrokerMode>,
): BrokerMode[] {
  return modes.filter(mode => !existingModes.has(mode) || hasText(values[mode]));
}

/** Only send credentials for new accounts or accounts the user is changing. */
export function buildTigerCredentials(
  modes: readonly BrokerMode[],
  values: TigerCredentialFormValues,
  existingModes: ReadonlySet<BrokerMode>,
): Partial<Record<BrokerMode, TigerCredential>> {
  const result: Partial<Record<BrokerMode, TigerCredential>> = {};
  for (const mode of tigerCredentialModes(modes, values, existingModes)) {
    result[mode] = {
      tiger_id: text(values.tiger_id),
      private_key: text(values.private_key),
      account: text(values[mode]),
    };
  }
  return result;
}

/** Return the fields needed to validate the selected credential changes. */
export function missingTigerCredentialFields(
  modes: readonly BrokerMode[],
  values: TigerCredentialFormValues,
  existingModes: ReadonlySet<BrokerMode>,
): string[] {
  const changed = tigerCredentialModes(modes, values, existingModes);
  if (changed.length === 0) return [];
  const missing: string[] = [];
  if (!hasText(values.tiger_id)) missing.push("tiger_id");
  if (!hasText(values.private_key)) missing.push("private_key");
  for (const mode of changed) if (!hasText(values[mode])) missing.push(mode);
  return missing;
}
