import type { JSONObject } from "./draft.ts";

/** Editing the authoritative balance removes obsolete global inputs once all venues have explicit balances. */
export function replaceVenueBalances(
  rows: JSONObject[], index: number, balances: string[], settings: JSONObject,
): { venues: JSONObject[]; settings: JSONObject } {
  const venues = rows.map((venue, position) => {
    if (position !== index) return venue;
    const next: JSONObject = { ...venue, starting_balances: balances };
    delete next.starting_balance;
    delete next.currency;
    delete next.base_currency;
    return next;
  });
  const nextSettings = { ...settings };
  if (venues.every(venue => Array.isArray(venue.starting_balances) && venue.starting_balances.length)) {
    delete nextSettings.initial_capital_major;
    delete nextSettings.base_currency;
  }
  return { venues, settings: nextSettings };
}
