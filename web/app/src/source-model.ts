export type SourceRow = Record<string, any>;
export const sourceIdentity = (row: SourceRow): string => String(row.family_id || row.bundle_id || row.id || row.source_name || "").trim();
export const sourceTitle = (row: SourceRow): string => String(row.family_name || row.bundle_name || row.source_name || row.id || "—");
export function localizedBundleLabel(labels:unknown,language:string,fallback:string):string {
 if(!labels||typeof labels!=="object")return fallback;
 const values=labels as Record<string,unknown>,locale=language.replace("_","-").toLowerCase();
 for(const key of [locale,locale.split("-")[0],"en"]){const value=values[key];if(typeof value==="string"&&value.trim())return value;}
 return fallback;
}
export const sourceMemberTitle = (member:SourceRow,language:string):string => localizedBundleLabel(
 member.nautilus_capability?.member_labels,language,String(member.label||member.id||"—"),
);
export const sourceBundleTitle = (member:SourceRow,language:string):string => localizedBundleLabel(
 member.nautilus_capability?.bundle_labels,language,String(member.nautilus_capability?.bundle_label||member.nautilus_capability?.bundle_id||"—"),
);
export function sourceCapability(member: SourceRow, capabilities: SourceRow | null): {value: SourceRow | null; origin: "snapshot" | "service" | "missing"} {
  const value = capabilities?.market_data_sources?.members?.find((item: SourceRow) => String(item.member_key || "") === String(member.id || member.key || ""));
  const snapshot=member.nautilus_capability;
  if(snapshot&&Object.keys(snapshot).length){
    const identity=["bundle_id","bundle_version","bundle_content_fingerprint"];
    const exact=!!value&&identity.every(key=>typeof snapshot[key]==="string"&&!!snapshot[key]&&snapshot[key]===value[key]);
    return exact?{value,origin:"service"}:{value:snapshot,origin:"snapshot"};
  }
  return {value:value || null,origin:value ? "service" : "missing"};
}
export function bookTypes(capabilities: SourceRow | null): string[] {
  return (capabilities?.simulated_venue_config?.fields?.find((field: SourceRow) => field.path === "book_type")?.options || []).map((item: any) => typeof item === "object" ? item.value : item).filter(Boolean);
}
